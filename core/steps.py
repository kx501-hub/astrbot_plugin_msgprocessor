"""A single ordered interpreter for live messages and offline previews.

Pure actions run directly. Only an external operation in a live invocation can
suspend execution, so the synchronous API also works inside a running event loop.
"""

from __future__ import annotations

from collections.abc import Awaitable, Generator
from dataclasses import dataclass, field
from io import StringIO
from typing import Any, TypeVar

from .conditions import evaluate
from .context import explain
from .http_render import render_image_http
from .matchers import iter_hits
from .models import MatchHit, MergePlan, ModuleResult, ProcessEffect, ProcessingContext, ProcessSegment
from .modules import BUILTIN_MODULES, review_llm_fallback, translate_llm_fallback
from .rules import EXTERNAL, SCOPES

MAX_SEGMENTS = 32
MAX_EXTERNAL_CALLS = 12
MAX_OUTPUT = 4_000_000

Step = dict[str, Any]
Segment = ProcessSegment
T = TypeVar("T")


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
        step = {**step, "label": step.get("label") or f"s{index}", "_ordinal": index}
        if step["id"] == "inject":
            groups.append((None, [step]))
        elif step["id"] in SCOPES:
            groups.append((step, []))
        else:
            groups[-1][1].append(step)
    return groups


def offline(pipeline: Generator[Awaitable[Any], Any, T]) -> T:
    """Finish a pure pipeline without creating or nesting an event loop."""
    try:
        next(pipeline)
    except StopIteration as finished:
        return finished.value
    raise RuntimeError("Offline processing must not request external operations")


def _external(
    step: Step, part: Segment, ctx: ProcessingContext, hit: MatchHit | None, run: Execution,
) -> Generator[Awaitable[Any], Any, Segment]:
    mid, cfg, text = step["id"], step.get("config", {}), part.text
    if run.budget.external_calls >= MAX_EXTERNAL_CALLS:
        return part
    if mid == "render_image":
        if hit and hit.region_text != ctx.message:
            return part
        run.budget.external_calls += 1
        data = yield render_image_http(text, cfg)
        return Segment(data, "image_base64", part.merge) if data else part
    callback = run.meta.get(mid)
    if callable(callback):
        run.budget.external_calls += 1
        value = yield callback(text, cfg, ctx, hit)
        if isinstance(value, str):
            return part.rewrite(value)
    fallback = translate_llm_fallback if mid == "translate_llm" else review_llm_fallback
    return part.rewrite(fallback(text, cfg))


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
            if part.type == "components" and mid not in {"merge", "halt", "noop"}:
                explain(effects, "skip", rid, "消息没有文字，跳过文本动作", label)
                continue
            if not step.get("enabled", True):
                explain(effects, "skip", rid, "动作已停用", label)
                continue
            passed, reason = evaluate(step.get("conditions"), part.text, run.values)
            if not passed:
                explain(effects, "skip", rid, reason, label)
                continue
            if mid == "merge":
                if part.merge:
                    explain(effects, "skip", rid, "已由前面的动作合并", label)
                    continue
                end = cfg.get("end_conditions")
                finish = bool(end) and evaluate(end, part.text, run.values)[0]
                mode = cfg.get("mode", "newline")
                plan = MergePlan(
                    rid, label, mode, float(cfg.get("seconds", 3)), finish,
                    blank_lines=int(cfg.get("blank_lines", 0)) if mode == "newline" else 0,
                )
                part = Segment(part.text, part.type, merge=plan)
                detail = "满足结束条件，合并后立即发送" if finish else f"加入合并，最多等待 {plan.seconds:g} 秒"
                explain(effects, "apply", rid, detail, label)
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
                    explain(effects, "jump", rid, f"跳到动作 {actions[destination]['_ordinal']}", label)
                continue
            if result.split_parts:
                extra = len(result.split_parts) - 1
                if run.budget.extra_parts + extra >= MAX_SEGMENTS:
                    explain(effects, "skip", rid, "已达到分段上限，保留当前段", label)
                    continue
                run.budget.extra_parts += extra
                parts = [
                    Segment(text, merge=part.merge.before_last() if part.merge and i < extra else part.merge)
                    for i, text in enumerate(result.split_parts)
                ]
                pending.extend((chunk, index) for chunk in reversed(parts))
                explain(effects, "apply", rid, f"拆为 {len(parts)} 段", label)
                break
            if len(result.text) > MAX_OUTPUT:
                explain(effects, "skip", rid, "输出过长，保留原文", label)
                continue
            if result.text != part.text:
                detail = ("已改写，字数不变" if len(part.text) == len(result.text)
                          else f"从 {len(part.text)} 字改为 {len(result.text)} 字")
                explain(effects, "apply", rid, detail, label)
                part = part.rewrite(result.text)
            else:
                explain(effects, "same", rid, "继续执行" if mid == "guard" else "文本无变化", label)
        else:
            done.append(Branch(part))
    return done


def transform_range(
    part: Segment, scope: Step, actions: list[Step], rule: Step, run: Execution
) -> Generator[Awaitable[Any], Any, list[Branch]]:
    """Apply the same local actions to outbound and request text."""
    cfg, rid, label = scope["config"], rule["id"], scope["label"]
    maximum = int((rule.get("limits") or {}).get("max_matches", 0))
    hits = iter_hits(part.text, cfg["matcher"], cfg.get("region"), maximum=maximum)
    output: list[Branch] = []
    buffer = StringIO()
    merge = None
    cursor = size = count = 0
    halted = False

    def append(fragment: Segment) -> None:
        nonlocal size, merge
        if fragment.merge:
            merge = fragment.merge if merge is None else merge.combine(fragment.merge)
        buffer.write(fragment.text)
        size += len(fragment.text)

    for hit in hits:
        start, end = hit.region_span.start, hit.region_span.end
        if count == 0:
            explain(run.effects, "apply", rid, "已定位匹配区域", label)
        ctx = ProcessingContext(part.text, rid, {"values": run.values, "hit_index": count})
        count += 1
        result = yield from _transform(part.slice(start, end), actions, ctx, hit, run)
        if not result:
            return []
        if any(branch.segment.type != "plain" for branch in result):
            return result
        if cursor < start:
            append(part.slice(cursor, start))
        for i, branch in enumerate(result):
            if i:
                output.append(Branch(Segment(buffer.getvalue(), merge=merge), halted=halted))
                buffer = StringIO()
                merge = None
            append(branch.segment)
            halted = branch.halted
        if size > MAX_OUTPUT:
            explain(run.effects, "skip", rid, "局部改写结果过长，保留原文", label)
            return [Branch(part)]
        cursor = end
        if halted:
            break
    if not count:
        explain(run.effects, "skip", rid, "未找到匹配范围，跳过这组动作", label)
        return [Branch(part)]
    if count > 1:
        explain(run.effects, "info", rid, f"共匹配 {count} 处", label)
    append(part.slice(cursor, len(part.text)))
    output.append(Branch(Segment(buffer.getvalue(), merge=merge), halted=halted))
    return output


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
                if not scope.get("enabled", True):
                    explain(run.effects, "skip", rid, "范围已停用", scope["label"])
                    output.append(branch)
                    continue
                passed, reason = evaluate(scope.get("conditions"), part.text, run.values)
                if not passed:
                    explain(run.effects, "skip", rid, reason or "范围已停用", scope["label"])
                    output.append(branch)
                    continue
            if scope and scope["id"] == "locate":
                if part.type == "components":
                    explain(run.effects, "skip", rid, "消息没有可定位的文字", scope["label"])
                    output.append(branch)
                    continue
                result = yield from transform_range(part, scope, actions, rule, run)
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
