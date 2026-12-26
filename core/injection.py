"""Apply composable LLM request rules without depending on AstrBot."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .conditions import evaluate
from .context import MessageContext, explain, render_template, selected_rules
from .models import ProcessEffect, ProcessingContext
from .modules import BUILTIN_MODULES, TEXT_MODULES
from .rules import SCHEMA_VERSION, injection_conditions, validate_rules

InjectionContext = MessageContext
validate_request_rules = validate_rules


@dataclass
class InjectionResult:
    prompt: str
    system_prompt: str
    parts: list[dict[str, Any]] = field(default_factory=list)
    blocks: list[dict[str, Any]] = field(default_factory=list)
    daily_dates: dict[str, str] = field(default_factory=dict)
    date: str = ""
    effects: list[ProcessEffect] = field(default_factory=list)


def _inject(
    result: InjectionResult, cfg: dict[str, Any], values: dict[str, str]
) -> tuple[str, str]:
    position = cfg["position"]
    text = render_template(cfg["template"], values, result.prompt).strip()
    if not text:
        return "", "模板展开后没有内容"
    if position == "message_replace":
        if not result.prompt.strip():
            return "", "原消息为空，跳过包装"
        if result.prompt.startswith("<msg ") and "</msg>" in result.prompt:
            return "", "消息已有 <msg> 包装"
        if result.prompt == text:
            return "", "替换后内容相同"
        result.prompt = text
    elif position == "message_start":
        result.prompt = text + ("\n\n" + result.prompt if result.prompt else "")
    elif position == "system_start":
        result.system_prompt = text + ("\n" + result.system_prompt if result.system_prompt else "")
    elif position == "system_end":
        result.system_prompt += ("\n" if result.system_prompt else "") + text
    else:
        result.parts.append({"text": text, "ephemeral": bool(cfg.get("ephemeral"))})
    return text, ""


def process_request(
    doc: dict[str, Any],
    prompt: str,
    system_prompt: str,
    context: InjectionContext,
    *,
    daily_dates: dict[str, str] | None = None,
    rule_ids: list[str] | None = None,
    now: datetime | None = None,
    trace: bool = False,
) -> InjectionResult:
    """Transform the request without persisting or mutating the inputs.

    Args:
        doc: Shared rules document.
        prompt: User message about to be sent to the model.
        system_prompt: Current model instructions.
        context: Session, sender and platform details.
        daily_dates: Applied dates by session, conversation, rule and step.
        rule_ids: Explicit preview selection, including disabled rules.
        now: Optional clock override.
        trace: Include bounded explanations for the editor.

    Returns:
        The request fields, changes and updated daily state.
    """
    result = InjectionResult(prompt, system_prompt, daily_dates=dict(daily_dates or {}))
    effects = result.effects if trace else None
    values = context.variables(prompt, now)
    result.date = values["date"]
    rules = selected_rules(doc, "llm_request", rule_ids)
    legacy_order = doc.get("schema_version", 6) < SCHEMA_VERSION
    deferred: list[tuple[dict[str, Any], list[tuple[int, dict[str, Any]]]]] = []

    def run_steps(rule: dict[str, Any], steps: list[tuple[int, dict[str, Any]]]) -> bool:
        rid = rule["id"]
        for index, step in steps:
            mid = step["id"]
            label = step.get("label") or f"s{index}"
            cfg = step.get("config", {})
            if not step.get("enabled", True):
                explain(effects, "skip", rid, "动作已停用", label)
                continue
            values.update(prompt=result.prompt, system_prompt=result.system_prompt)
            target = cfg.get("field", "prompt") if mid in TEXT_MODULES else "prompt"
            current = values[target]
            passed, reason = evaluate(step.get("conditions"), current, values)
            if passed and mid == "inject" and cfg.get("when"):
                passed, reason = evaluate(injection_conditions(cfg["when"]), current, values)
            if not passed:
                explain(effects, "skip", rid, reason, label)
                continue
            if mid == "halt":
                explain(effects, "stop", rid, "结束这条规则", label)
                return True
            if mid == "inject":
                daily = cfg.get("schedule") == "daily"
                if daily:
                    state_key = json.dumps([
                        context.umo, context.conversation_id or context.session_id,
                        rid, str(cfg.get("state_id") or label),
                    ])
                    if result.daily_dates.get(state_key) == result.date:
                        explain(effects, "skip", rid, "本对话今天已注入", label)
                        continue
                text, reason = _inject(result, cfg, values)
                if reason:
                    explain(effects, "skip", rid, reason, label)
                    continue
                if daily:
                    result.daily_dates[state_key] = result.date
                position = cfg["position"]
                detail = {
                    "message_replace": "已替换用户消息", "message_start": "已添加到用户消息开头",
                    "message_end": "已添加附加内容", "system_start": "已添加到系统提示词开头",
                    "system_end": "已添加到系统提示词末尾",
                }[position]
                block = {"text": text, "text_len": len(text), "ephemeral": bool(cfg.get("ephemeral"))}
            elif mid in TEXT_MODULES:
                ctx = ProcessingContext(current, rid, {"values": values})
                text = BUILTIN_MODULES[mid](current, cfg, ctx, None).text
                if text == current:
                    explain(effects, "same", rid, "文本无变化", label)
                    continue
                setattr(result, target, text)
                position = target
                title = "用户消息" if target == "prompt" else "系统提示词"
                detail = f"{title}从 {len(current)} 字改为 {len(text)} 字"
                # Do not copy potentially sensitive system prompts into plugin reports.
                block = {"before_len": len(current), "text_len": len(text)}
            else:
                continue
            result.blocks.append({
                "rule_id": rid, "step": label, "position": position, "module": mid,
                "priority": rule.get("priority", 0), **block,
            })
            explain(effects, "apply", rid, detail, label)
        return False

    for rule in rules:
        rid = rule["id"]
        values.update(prompt=result.prompt, system_prompt=result.system_prompt)
        passed, reason = evaluate(rule.get("conditions"), result.prompt, values)
        limit = int((rule.get("limits") or {}).get("max_message_length", 0))
        if limit and len(result.prompt) > limit:
            passed, reason = False, "超过规则字数上限"
        if not passed:
            explain(effects, "miss", rid, reason)
            continue
        explain(effects, "match", rid, "满足生效条件")
        now_steps, later = [], []
        for index, step in enumerate(rule.get("pipeline", []), 1):
            if (rule.get("defer_daily", legacy_order) and step.get("id") == "inject"
                    and step.get("config", {}).get("schedule") == "daily"):
                later.append((index, step))
            else:
                now_steps.append((index, step))
        halted = run_steps(rule, now_steps)
        if later and not halted:
            deferred.append((rule, later))
        if rule.get("stop"):
            explain(effects, "stop", rid, "停止执行后续规则")
            break
    for rule, steps in deferred:
        explain(effects, "info", rule["id"], "按旧顺序执行每日注入")
        run_steps(rule, steps)
    return result
