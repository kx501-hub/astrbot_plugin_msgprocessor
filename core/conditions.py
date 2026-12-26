# -*- coding: utf-8 -*-
"""Composable predicates and numeric, date and regular expression guards."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

_DEFAULT_DATE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("%Y-%m-%d", r"\d{4}-\d{2}-\d{2}"),
    ("%Y/%m/%d", r"\d{4}/\d{2}/\d{2}"),
    ("%Y.%m.%d", r"\d{4}\.\d{2}\.\d{2}"),
    ("%Y年%m月%d日", r"\d{4}年\d{1,2}月\d{1,2}日"),
)

_DATE_OPS = frozenset(
    {
        "date_before_at",
        "date_after_at",
        "date_within_days",
        "date_outside_days",
    }
)

_NUMBER_SCAN = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")

_REGEX_OPS = frozenset({"regex_search", "regex_match"})

_COMPARATORS: dict[str, Callable[[float, float], bool]] = {
    "gt": lambda a, b: a > b,
    "gte": lambda a, b: a >= b,
    "lt": lambda a, b: a < b,
    "lte": lambda a, b: a <= b,
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
}


def regex_flags(raw: Any) -> int:
    """Accept only flags that make sense for text matching."""
    names = raw.split(",") if isinstance(raw, str) else raw or []
    bits = 0
    if not isinstance(names, (list, tuple)):
        raise ValueError("请检查正则选项格式")
    for name in names:
        key = str(name).strip().upper().removeprefix("RE.")
        if key in {"A", "ASCII", "I", "IGNORECASE", "M", "MULTILINE", "S", "DOTALL",
                   "U", "UNICODE", "X", "VERBOSE"}:
            bits |= int(re.RegexFlag[key])
        elif key:
            raise ValueError(f"不支持的正则选项 {name}")
    return bits


def _flag_true(raw: Any) -> bool:
    return str(raw or "false").strip().lower() in ("true", "1", "yes")


def _parse_float(raw: Any, default: float) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _parse_datetime_literal(raw: str, cfg: dict[str, Any]) -> datetime | None:
    text = raw.strip()
    if not text:
        return None
    fmt_raw = cfg.get("format") or cfg.get("date_format") or "%Y-%m-%d"
    formats = [str(fmt_raw)] if str(fmt_raw).strip() else ["%Y-%m-%d"]
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_date_from_text(text: str, cfg: dict[str, Any]) -> datetime | None:
    regex = cfg.get("regex") or cfg.get("date_regex")
    if isinstance(regex, str) and regex.strip():
        try:
            m = re.search(regex, text, flags=regex_flags(cfg.get("regex_flags")))
        except re.error:
            m = None
        if not m:
            return None
        raw = (m.group(1) or '') if m.lastindex else m.group(0)
        return _parse_datetime_literal(raw, cfg)

    for fmt, pat in _DEFAULT_DATE_PATTERNS:
        m = re.search(pat, text)
        if not m:
            continue
        try:
            return datetime.strptime(m.group(0), fmt)
        except ValueError:
            continue
    return None


def _parse_anchor_datetime(cfg: dict[str, Any]) -> datetime | None:
    raw = cfg.get("at") or cfg.get("anchor") or cfg.get("value")
    if not isinstance(raw, str):
        return None
    return _parse_datetime_literal(raw, cfg)


def _extract_number(text: str, cfg: dict[str, Any]) -> float | None:
    regex = cfg.get("regex")
    if isinstance(regex, str) and regex.strip():
        try:
            m = re.search(regex, text, flags=regex_flags(cfg.get("regex_flags")))
        except re.error:
            m = None
        if not m:
            return None
        raw = (m.group(1) or '') if m.lastindex else m.group(0)
        try:
            return float(raw.strip())
        except ValueError:
            return None

    m = _NUMBER_SCAN.search(text)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _eval_date_op(
    op: str, parsed: datetime, cfg: dict[str, Any], now: datetime | None
) -> bool:
    dt = _as_utc(parsed)

    if op == "date_before_at":
        anchor = _parse_anchor_datetime(cfg)
        if anchor is None:
            return False
        return dt < _as_utc(anchor)

    if op == "date_after_at":
        anchor = _parse_anchor_datetime(cfg)
        if anchor is None:
            return False
        return dt >= _as_utc(anchor)

    days = _parse_float(cfg.get("days"), 7.0)
    age = _as_utc(now or datetime.now(timezone.utc)) - dt
    if op == "date_outside_days":
        return age > timedelta(days=days)
    if op == "date_within_days":
        return age <= timedelta(days=days)
    return False


def _regex_pattern(cfg: dict[str, Any]) -> str | None:
    raw = cfg.get("pattern") or cfg.get("regex")
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    return text or None


def _eval_regex_op(op: str, text: str, cfg: dict[str, Any]) -> bool:
    pattern = _regex_pattern(cfg)
    if pattern is None:
        return False
    flags = regex_flags(cfg.get("regex_flags"))
    try:
        if op == "regex_match":
            matched = re.fullmatch(pattern, text, flags=flags) is not None
        else:
            matched = re.search(pattern, text, flags=flags) is not None
    except re.error:
        return False
    if not matched:
        return _flag_true(cfg.get("if_no_match"))
    return True


def _compare_op_parts(op: str) -> tuple[str, str] | None:
    for prefix, kind in (("number_", "number"), ("length_", "length")):
        if not op.startswith(prefix):
            continue
        cmp_key = op[len(prefix) :]
        if cmp_key in _COMPARATORS:
            return kind, cmp_key
    return None


def _text_length(text: str, cfg: dict[str, Any]) -> int:
    """当前工作区字数；``count`` 可选 ``chars``（默认）或 ``chars_no_ws``（忽略空白）。"""
    mode = str(cfg.get("count") or "chars").strip().lower()
    if mode == "chars_no_ws":
        return len(re.sub(r"\s+", "", text))
    return len(text)


def eval_condition(text: str, cfg: dict[str, Any], *, now: datetime | None = None) -> bool:
    """单条运算型条件，作用于当前工作区文本；未配置 op 时视为恒成立。"""
    op = str(cfg.get("op") or "").strip().lower()
    if not op:
        return True

    source = text

    if op in _DATE_OPS:
        parsed = _parse_date_from_text(source, cfg)
        if parsed is None:
            return _flag_true(cfg.get("if_no_date"))
        return _eval_date_op(op, parsed, cfg, now)

    if op in _REGEX_OPS:
        return _eval_regex_op(op, source, cfg)

    parts = _compare_op_parts(op)
    if parts is not None:
        kind, cmp_key = parts
        threshold = _parse_float(cfg.get("value"), 0.0)
        fn = _COMPARATORS[cmp_key]
        if kind == "number":
            parsed = _extract_number(source, cfg)
            if parsed is None:
                return _flag_true(cfg.get("if_missing"))
            return fn(parsed, threshold)
        if kind == "length":
            return fn(float(_text_length(source, cfg)), threshold)

    return False


FIELD_NAMES = {
    "components": "消息组件",
    "text": "当前文本", "original": "原始文本", "length": "当前字数", "number": "文本中的数字",
    "prompt": "用户消息", "system_prompt": "系统提示词", "incoming": "收到的消息",
    "chat": "会话类型", "source": "消息来源", "user_id": "用户 ID", "user_nickname": "用户昵称",
    "group_id": "群 ID", "session_id": "会话 ID", "umo": "会话标识", "self_id": "机器人 ID",
    "platform": "平台", "platform_id": "平台实例", "date": "日期", "time": "时间", "weekday": "星期",
}
TEXT_OPERATORS = {
    "equals", "contains", "startswith", "endswith", "regex", "one_of", "contains_any", "empty",
}
NUMERIC_OPERATORS = set(_COMPARATORS)


def _compare(node: dict[str, Any], text: str, values: dict[str, str]) -> bool:
    field, op = node["field"], node["op"]
    if field in {"length", "number"}:
        return eval_condition(text, {**node, "op": f"{field}_{op}"})
    actual = text if field == "text" else values.get(field, "")
    expected = node.get("value", "")
    if op == "has":
        return expected in actual.split(",")
    if op == "empty":
        return not actual.strip()
    if op == "between":
        start, end = expected
        current = actual[:5] if field == "time" else actual
        if field == "time" and start > end:
            return current >= start or current <= end
        return start <= current <= end
    if op == "regex":
        flags = regex_flags(node.get("regex_flags"))
        if node.get("ignore_case"):
            flags |= re.IGNORECASE
        return re.search(expected, actual, flags=flags) is not None
    if field == "time":
        actual = actual[:5]
    if node.get("ignore_case"):
        actual = actual.casefold()
        expected = (
            [item.casefold() for item in expected] if isinstance(expected, list)
            else expected.casefold()
        )
    if op == "one_of":
        return actual in expected
    if op == "contains_any":
        return any(item in actual for item in expected)
    if op == "contains":
        return expected in actual
    if op == "startswith":
        return actual.startswith(expected)
    if op == "endswith":
        return actual.endswith(expected)
    return actual == expected


def evaluate(
    node: dict[str, Any] | None, text: str, values: dict[str, str]
) -> tuple[bool, str]:
    """Return a match and the first useful explanation without disclosing values."""
    if not node:
        return True, ""
    if "items" in node:
        every = node.get("mode", "all") == "all"
        passed = every
        reason = ""
        for index, item in enumerate(node["items"], 1):
            matched, detail = evaluate(item, text, values)
            if matched != every:
                passed = matched
                reason = "" if passed else f"条件 {index} · {detail}"
                break
        if not passed and not every:
            reason = "没有满足任一条件"
    else:
        passed = _compare(node, text, values)
        reason = f"{FIELD_NAMES[node['field']]}不符合条件"
    if node.get("negate"):
        return not passed, "命中了排除条件" if passed else ""
    return passed, "" if passed else reason
