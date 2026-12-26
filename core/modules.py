# -*- coding: utf-8 -*-
"""内置处理模块注册表。

变换模块对当前工作区文本操作；作用域由 ``locate`` 划定，模块内不再切换范围。
replace 默认使用字面量 ``str.replace``。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable

from .conditions import eval_condition, regex_flags
from .context import render_template
from .models import MatchHit, ModuleResult, ProcessingContext
from .markers import has_literal_marker, split_by_literal_marker, unescape_config_literal

ModuleFn = Callable[[str, dict[str, Any], ProcessingContext, MatchHit | None], ModuleResult]

TEXT_MODULES = frozenset({"replace", "delete", "prepend", "append", "template", "trim", "clear"})

_GUARD_OUTCOMES = frozenset({"pass", "block", "halt", "goto"})


def _parse_guard_outcome(raw: Any, *, default: str = "pass") -> str:
    s = str(raw or default).strip().lower()
    return s if s in _GUARD_OUTCOMES else default


def _guard_result(text: str, outcome: str, cfg: dict[str, Any], when_key: str) -> ModuleResult:
    if outcome == "block":
        return ModuleResult(text="", drop=True)
    if outcome == "halt":
        return ModuleResult(text, halt=True)
    if outcome == "goto":
        target = str(cfg.get(f"{when_key}_goto") or "").strip()
        if target:
            return ModuleResult(text, goto=target)
        return ModuleResult(text)
    return ModuleResult(text)


def mod_guard(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """条件守卫：对当前工作区文本做运算型判断，按成立/不成立配置 pass / block / halt / goto。"""
    timestamp = ctx.extra.get("values", {}).get("datetime")
    now = datetime.fromisoformat(timestamp) if timestamp else None
    matched = eval_condition(text, cfg, now=now)
    when_key = "when_true" if matched else "when_false"
    outcome = _parse_guard_outcome(cfg.get(when_key), default="pass")
    return _guard_result(text, outcome, cfg, when_key)


def mod_noop(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    _ = cfg, ctx, hit
    return ModuleResult(text)


def mod_replace(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """在当前工作区内替换：默认字面量；可选 regex 模式（re.sub）。"""
    old = cfg.get("from")
    if not isinstance(old, str) or not old:
        return ModuleResult(text)
    new = str(cfg.get("to", ""))
    count = int(cfg.get("count") or 0)
    if cfg.get("regex"):
        return ModuleResult(re.sub(old, new, text, count=count, flags=regex_flags(cfg.get("regex_flags"))))
    if cfg.get("ignore_case"):
        return ModuleResult(re.sub(re.escape(old), lambda _: new, text, count=count, flags=re.I))
    return ModuleResult(text.replace(old, new, count or -1))


def mod_template(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """Format the current text and optional regex captures."""
    values = dict(ctx.extra.get("values", {}))
    if hit:
        values.update({f"group{i}": value or "" for i, value in enumerate(hit.groups, 1)})
        values["match"] = hit.region_text
    return ModuleResult(render_template(cfg.get("template", ""), values, text))


def mod_trim(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """Remove whitespace at the edges or normalize repeated blank lines."""
    mode = cfg.get("mode", "both")
    if mode == "lines":
        return ModuleResult(re.sub(r"(?:\r?\n[^\S\r\n]*){2,}(?=\r?\n)", "\n", text))
    if mode == "spaces":
        return ModuleResult(re.sub(r"[^\S\r\n]+", " ", text))
    if mode == "left":
        return ModuleResult(text.lstrip())
    if mode == "right":
        return ModuleResult(text.rstrip())
    return ModuleResult(text.strip())


def mod_split(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """Split long texts without discarding any remaining content."""
    mode = cfg.get("mode", "paragraph")
    if mode == "length":
        size = int(cfg.get("size", 500))
        parts = [text[i:i + size] for i in range(0, min(len(text), 31 * size), size)]
        if len(text) > 31 * size:
            parts.append(text[31 * size:])
    else:
        pattern = r"\r?\n" if mode == "line" else r"\r?\n(?:[^\S\r\n]*\r?\n)+"
        if mode == "regex":
            pattern = cfg["pattern"]
        parts = []
        cursor = 0
        for match in re.finditer(pattern, text):
            part = text[cursor:match.start()]
            if part.strip():
                parts.append(part)
            cursor = match.end()
            if len(parts) >= 31:
                break
        if text[cursor:].strip():
            parts.append(text[cursor:])
    if len(parts) <= 1:
        return ModuleResult(parts[0] if parts else text)
    return ModuleResult(parts[0], split_parts=parts)


def translate_llm_fallback(text: str, cfg: dict[str, Any]) -> str:
    """未注入 AI翻译或调用失败时的回退：前缀 + 原文。"""
    prefix = unescape_config_literal(str(cfg.get("prefix", "[译]")))
    return prefix + text


def review_llm_fallback(text: str, cfg: dict[str, Any]) -> str:
    """未注入 AI 二审或调用失败时的回退：保持原文。"""
    _ = cfg
    return text


def mod_append(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    _ = ctx, hit
    suffix = unescape_config_literal(str(cfg.get("text", "")))
    return ModuleResult(text + suffix)


def mod_prepend(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """在命中段前拼接字面量前缀（``prefix + text``）。"""
    _ = ctx, hit
    prefix = unescape_config_literal(str(cfg.get("prefix", "")))
    return ModuleResult(prefix + text)


_MARKER_ACTIONS = frozenset({"split", "block", "delete", "replace"})


def _parse_marker_action(cfg: dict[str, Any]) -> str:
    action = str(cfg.get("action", "split")).strip().lower()
    return action if action in _MARKER_ACTIONS else "split"


def mod_marker(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """按字面量标记处理：分割 / 含标记时拦截、删除或替换整段工作区文本。"""
    _ = ctx, hit
    action = _parse_marker_action(cfg)
    if action == "split":
        parts = split_by_literal_marker(text, cfg)
        if len(parts) <= 1:
            return ModuleResult(parts[0] if parts else text)
        return ModuleResult(text=parts[0], split_parts=parts)
    if action == "block":
        if has_literal_marker(text, cfg):
            return ModuleResult(text="", drop=True)
        return ModuleResult(text)
    if action == "delete":
        if has_literal_marker(text, cfg):
            return ModuleResult("")
        return ModuleResult(text)
    if action == "replace":
        if has_literal_marker(text, cfg):
            replacement = str(cfg.get("replacement", ""))
            return ModuleResult(replacement)
        return ModuleResult(text)
    return ModuleResult(text)


def mod_delete(text: str, cfg: dict[str, Any], ctx: ProcessingContext, hit: MatchHit | None) -> ModuleResult:
    """删除当前工作区内所有与 ``from`` 相同的字面量。"""
    _ = ctx, hit
    out = text
    old = cfg.get("from")
    if (not isinstance(old, str)) or old == "":
        return ModuleResult(out)

    out = out.replace(old, "")
    return ModuleResult(out)


BUILTIN_MODULES: dict[str, ModuleFn] = {
    "noop": mod_noop,
    "template": mod_template,
    "trim": mod_trim,
    "split": mod_split,
    "clear": lambda *_: ModuleResult(""),
    "block": lambda *_: ModuleResult("", drop=True),
    "halt": lambda text, *_: ModuleResult(text, halt=True),
    "replace": mod_replace,
    "delete": mod_delete,
    "prepend": mod_prepend,
    "append": mod_append,
    "guard": mod_guard,
    "marker": mod_marker,
}


def get_module(mid: str) -> ModuleFn | None:
    return BUILTIN_MODULES.get(mid)
