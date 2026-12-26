"""A single ordered interpreter for live messages and offline previews.

Pure actions run directly. Only an external operation in a live invocation can
suspend execution, so the synchronous API also works inside a running event loop.
"""

from __future__ import annotations

from collections.abc import Awaitable, Generator
from dataclasses import dataclass, field
from typing import Any

from .conditions import evaluate
from .context import explain
from .http_render import render_image_http
from .matchers import find_hits
from .models import MatchHit, ModuleResult, ProcessEffect, ProcessingContext, ProcessSegment
from .modules import BUILTIN_MODULES, review_llm_fallback, translate_llm_fallback
from .rules import EXTERNAL, SCOPES

MAX_SEGMENTS = 32
MAX_EXTERNAL_CALLS = 12
MAX_OUTPUT = 4_000_000

Step = dict[str, Any]
Segment = ProcessSegment


@dataclass
class Budget:
    """Shared by all text components and branches of one original chain."""

    extra_parts: int = 0
    external_calls: int = 0


@dataclass
class Execution:
    values: dict[str, str]
    meta: dict[str, Any]
    live: bool
    effects: list[ProcessEffect] | None
    budget: Budget = field(default_factory=Budget)


@dataclass
class Branch:
    segment: Segment
    halted: bool = False
    stopped: bool = False


def sections(pipeline: list[Step]) -> list[tuple[Step | None, list[Step]]]:
    """A scope boundary always owns its following actions, even when disabled."""
    groups: list[tuple[Step | None, list[Step]]] = [(None, [])]
    for index, step in enumerate(pipeline, 1):
        if not step.get("label"):
            step = {**step, "label": f"s{index}"}
        if step["id"] in SCOPES:
            groups.append((step, []))
        else:
            groups[-1][1].append(step)
    return groups


def _external(
    step: Step, part: Segment, ctx: ProcessingContext, hit: MatchHit | None, run: Execution,
) -> Generator[Awaitable[Any], Any, Segment]:
    mid, cfg, text = step["id"], step.get("config", {}), part.text
    if mid == "mention":
        callback = run.meta.get(mid)
        if callable(callback) and "@" in text:
            mentions = yield callback(text)
            if isinstance(mentions, str):
                return part.rewrite(mentions)
            return Segment(text, mentions=tuple(mentions))
        return part
    if run.budget.external_calls >= MAX_EXTERNAL_CALLS:
        return part
    if mid == "render_image":
        if hit and hit.region_text != ctx.message:
            return part
        run.budget.external_calls += 1
        data = yield render_image_http(text, cfg)
        return Segment(data, "image_base64") if data else part
    callback = run.meta.get(mid)
    if callable(callback):
        run.budget.external_calls += 1
        value = yield callback(text, cfg, ctx, hit)
        if isinstance(value, str):
            return part.rewrite(value)
    fallback = translate_llm_fallback if mid == "translate_llm" else review_llm_fallback
    return part.rewrite(fallback(text, cfg))


def _split(part: Segment, chunks: list[str]) -> list[Segment]:
    if not part.mentions:
        return [Segment(chunk) for chunk in chunks]
    cursor = 0
    output = []
    for chunk in chunks:
        start = part.text.find(chunk, cursor)
        if start < 0:
            output.append(Segment(chunk))
            continue
        cursor = start + len(chunk)
        output.append(part.slice(start, cursor))
    return output


def _transform(
    part: Segment, actions: list[Step], ctx: ProcessingContext,
    hit: MatchHit | None, run: Execution,
) -> Generator[Awaitable[Any], Any, list[Branch]]:
    rid, effects = ctx.rule_id, run.effects
    labels = {step["label"]: i for i, step in enumerate(actions)}
    pending = [(part, 0)]
    done: list[Branch] = []
    while pending:
        part, index = pending.pop()
        while index < len(actions):
            step = actions[index]
            index += 1
            mid, label, cfg = step["id"], step["label"], step.get("config", {})
            if not step.get("enabled", True):
                explain(effects, "skip", rid, "动作已停用", label)
                continue
            passed, reason = evaluate(step.get("conditions"), part.text, run.values)
            if not passed:
                explain(effects, "skip", rid, reason, label)
                continue
            if mid in EXTERNAL:
                if not run.live:
                    explain(effects, "external", rid, "预览保留原文，实际发送时调用外部服务", label)
                    continue
                part = yield from _external(step, part, ctx, hit, run)
                if part.type != "plain":
                    done.append(Branch(part, stopped=True))
                    break
                continue
            if mid == "translate_stub":
                result = ModuleResult(translate_llm_fallback(part.text, cfg))
            else:
                result = BUILTIN_MODULES[mid](part.text, cfg, ctx, hit)
            if result.drop:
                explain(effects, "drop", rid, "已拦截当前消息段", label)
                break
            if result.halt:
                done.append(Branch(part, halted=True))
                explain(effects, "stop", rid, "结束这条规则", label)
                break
            if result.goto:
                destination = labels.get(result.goto, -1)
                if destination >= index:
                    index = destination
                    explain(effects, "jump", rid, f"跳到 {result.goto}", label)
                continue
            if result.split_parts:
                extra = len(result.split_parts) - 1
                if run.budget.extra_parts + extra >= MAX_SEGMENTS:
                    explain(effects, "skip", rid, "已达到分段上限，保留当前段", label)
                    continue
                run.budget.extra_parts += extra
                parts = _split(part, result.split_parts)
                pending.extend((chunk, index) for chunk in reversed(parts))
                explain(effects, "apply", rid, f"拆为 {len(parts)} 段", label)
                break
            if len(result.text) > MAX_OUTPUT:
                explain(effects, "skip", rid, "输出过长，保留原文", label)
                continue
            if result.text != part.text:
                explain(effects, "apply", rid, f"从 {len(part.text)} 字改为 {len(result.text)} 字", label)
                part = part.rewrite(result.text)
            else:
                explain(effects, "same", rid, "继续执行" if mid == "guard" else "文本无变化", label)
        else:
            done.append(Branch(part))
    return done


def _local(
    part: Segment, scope: Step, actions: list[Step], rule: Step, run: Execution
) -> Generator[Awaitable[Any], Any, list[Branch]]:
    cfg, rid, label = scope["config"], rule["id"], scope["label"]
    maximum = int((rule.get("limits") or {}).get("max_matches", 0))
    hits = find_hits(part.text, 0, cfg["matcher"], cfg.get("region"), max_matches=maximum)
    if not hits:
        explain(run.effects, "skip", rid, "未找到匹配范围，跳过这组动作", label)
        return [Branch(part)]
    explain(run.effects, "apply", rid, f"找到 {len(hits)} 处匹配", label)
    output: list[Branch] = []
    fragments: list[Segment] = []
    cursor = 0
    halted = False
    size = 0
    for index, hit in enumerate(hits):
        start, end = hit.region_span.start, hit.region_span.end
        if start < cursor:
            continue
        ctx = ProcessingContext(part.text, rid, {
            "values": run.values, "hit_index": index, "hit_count": len(hits),
        })
        result = yield from _transform(part.slice(start, end), actions, ctx, hit, run)
        if not result:
            return []
        if result[0].segment.type != "plain":
            return result
        fragments.append(part.slice(cursor, start))
        size += start - cursor
        for i, branch in enumerate(result):
            if i:
                output.append(Branch(_join(fragments), halted=halted))
                fragments = []
            fragments.append(branch.segment)
            size += len(branch.segment.text)
            halted |= branch.halted
        if size > MAX_OUTPUT:
            explain(run.effects, "skip", rid, "局部改写结果过长，保留原文", label)
            return [Branch(part)]
        cursor = end
        if halted:
            break
    fragments.append(part.slice(cursor, len(part.text)))
    output.append(Branch(_join(fragments), halted=halted))
    return output


def _join(parts: list[Segment]) -> Segment:
    mentions = []
    offset = 0
    for part in parts:
        mentions.extend(m.shift(offset) for m in part.mentions)
        offset += len(part.text)
    return Segment("".join(p.text for p in parts), mentions=tuple(mentions))


def apply_rule(
    part: Segment, rule: Step, groups: list[tuple[Step | None, list[Step]]], run: Execution,
) -> Generator[Awaitable[Any], Any, list[Branch]]:
    """Apply a rule to one batch and return independent branches in send order."""
    rid = rule["id"]
    maximum = int((rule.get("limits") or {}).get("max_message_length", 0))
    if maximum and len(part.text) > maximum:
        explain(run.effects, "miss", rid, "超过规则字数上限")
        return [Branch(part)]
    passed, reason = evaluate(rule.get("conditions"), part.text, run.values)
    if not passed:
        explain(run.effects, "miss", rid, reason)
        return [Branch(part)]
    explain(run.effects, "match", rid, "满足生效条件")
    branches = [Branch(part)]
    for scope, actions in groups:
        if not actions:
            continue
        output = []
        for branch in branches:
            part = branch.segment
            if branch.stopped or branch.halted:
                output.append(branch)
                continue
            if scope:
                passed, reason = evaluate(scope.get("conditions"), part.text, run.values)
                if not scope.get("enabled", True) or not passed:
                    explain(run.effects, "skip", rid, reason or "范围已停用", scope["label"])
                    output.append(branch)
                    continue
            if scope and scope["id"] == "locate":
                result = yield from _local(part, scope, actions, rule, run)
            else:
                ctx = ProcessingContext(part.text, rid, {"values": run.values})
                result = yield from _transform(part, actions, ctx, None, run)
            output.extend(result)
        branches = output
    if rule.get("stop"):
        for branch in branches:
            branch.stopped = True
        explain(run.effects, "stop", rid, "停止执行后续规则")
    return branches
