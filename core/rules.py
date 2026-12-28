"""Rules shared by live processing, Pages storage and isolated previews."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from .conditions import FIELD_NAMES, NUMERIC_OPERATORS, TEXT_OPERATORS, regex_flags
from .modules import BUILTIN_MODULES, TEXT_MODULES

SCHEMA_VERSION = 7
POSITIONS = {"system_start", "system_end", "message_start", "message_end", "message_replace"}
EXTERNAL = {"translate_llm", "review_llm", "render_image"}
SCOPES = {"locate", "whole"}
REQUEST = TEXT_MODULES | SCOPES | {"inject", "noop", "halt"}
OUTBOUND = set(BUILTIN_MODULES) | EXTERNAL | SCOPES | {"translate_stub", "merge"}
GUARDS = {
    "regex_search", "regex_match", "date_before_at", "date_after_at",
    "date_within_days", "date_outside_days",
} | {f"{prefix}_{op}" for prefix in ("number", "length") for op in NUMERIC_OPERATORS}


def _text(value: Any, title: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ValueError(f"请填写{title}")
    return value


def _integer(value: Any, title: str, minimum: int | None = 0) -> int:
    if isinstance(value, bool) or not re.fullmatch(r"[+-]?\d+", str(value)):
        raise ValueError(f"{title}必须是整数")
    number = int(value)
    if minimum is not None and number < minimum:
        raise ValueError(f"{title}不能小于 {minimum}")
    return number


def _number(value: Any, title: str) -> float:
    try:
        number = float(value)
        if not isinstance(value, bool) and math.isfinite(number):
            return number
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError(f"请填写有效的{title}")


def _choice(value: Any, options: set[str], title: str) -> None:
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"请检查{title}，无法识别「{value}」")


def _regex(pattern: Any, flags: Any = None, replacement: str | None = None) -> re.Pattern[str]:
    try:
        rx = re.compile(_text(pattern, "正则表达式"), regex_flags(flags))
        if replacement is not None:
            rx.sub(replacement, "")
        return rx
    except (re.error, IndexError, OverflowError, RecursionError) as exc:
        raise ValueError(f"请检查正则表达式或替换分组（{exc}）") from exc


def validate_conditions(node: Any, target: str, depth: int = 0) -> None:
    """Reject incomplete or ambiguous expressions, including nested groups."""
    if not isinstance(node, dict):
        raise ValueError("条件必须是对象")
    if "ignore_case" in node and not isinstance(node["ignore_case"], bool):
        raise ValueError("忽略大小写必须为布尔值")
    if "negate" in node and not isinstance(node["negate"], bool):
        raise ValueError("取反必须为布尔值")
    if "items" in node:
        if depth >= 6:
            raise ValueError("条件组最多嵌套 6 层")
        _choice(node.get("mode", "all"), {"all", "any"}, "条件组合方式")
        items = node["items"]
        if not isinstance(items, list) or not items:
            raise ValueError("请添加条件或移除空条件组")
        for index, item in enumerate(items, 1):
            try:
                validate_conditions(item, target, depth + 1)
            except ValueError as exc:
                raise ValueError(f"条件 {index} · {exc}") from exc
        return
    field = node.get("field")
    allowed = set(FIELD_NAMES)
    allowed -= {"prompt", "system_prompt"} if target == "outbound" else {"source"}
    _choice(field, allowed, "条件字段")
    op, value = node.get("op"), node.get("value")
    if field == "components":
        _choice(op, {"has"}, "组件判断方式")
        _choice(value, {"Plain", "Image", "At", "Reply", "Record", "Video", "File", "Face"}, "消息组件")
        return
    if field in {"length", "number"}:
        _choice(op, NUMERIC_OPERATORS, "比较方式")
        _number(value, "比较值")
        if field == "number" and node.get("regex"):
            _regex(node["regex"], node.get("regex_flags"))
        return
    if field in {"time", "date"}:
        _choice(op, {"equals", "between"}, "时间条件")
        dates = value if op == "between" else [value]
        if not isinstance(dates, list) or len(dates) != (2 if op == "between" else 1):
            raise ValueError("请填写完整时间范围")
        fmt = "%H:%M" if field == "time" else "%Y-%m-%d"
        for date in dates:
            try:
                if datetime.strptime(date, fmt).strftime(fmt) != date:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValueError("请填写有效的日期或时间") from exc
        if field == "date" and dates[0] > dates[-1]:
            raise ValueError("结束日期不能早于开始日期")
        return
    _choice(op, TEXT_OPERATORS, "判断方式")
    if op in {"one_of", "contains_any"}:
        if not isinstance(value, list) or not value or any(
            not isinstance(v, str) or not v.strip() for v in value
        ):
            raise ValueError("请填写至少一个有效选项")
    elif op != "empty":
        _text(value, "条件值")
        if op == "regex":
            _regex(value, node.get("regex_flags"))


def _validate_location(cfg: dict[str, Any]) -> None:
    matcher = cfg.get("matcher", {})
    region = cfg.get("region") or {}
    if not isinstance(matcher, dict) or not isinstance(region, dict):
        raise ValueError("请检查定位范围")
    kind = matcher.get("type", "regex")
    _choice(kind, {"simple", "regex", "marker", "anchor_slice"}, "定位方式")
    if kind == "regex":
        rx = _regex(matcher.get("pattern"), matcher.get("flags"))
        _choice(region.get("kind", "match"), {"match", "group"}, "正则范围")
        if region.get("kind") == "group":
            name = region.get("name")
            if name is not None and not name and "index" not in region:
                raise ValueError("请填写分组名称")
            if name:
                if name not in rx.groupindex:
                    raise ValueError(f"正则中没有名为「{name}」的分组")
            elif _integer(region.get("index", 0), "分组编号") > rx.groups:
                raise ValueError(f"正则中只有 {rx.groups} 个分组")
    elif kind == "simple":
        _choice(matcher.get("op", "contains"), {
            "equals", "contains", "startswith", "endswith", "not_contains"
        }, "匹配方式")
        _text(matcher.get("value"), "要定位的文本")
    elif kind == "marker":
        _text(matcher.get("literal"), "标记")
    else:
        for key in ("start", "end"):
            edge = matcher.get(key)
            if edge:
                if not isinstance(edge, dict):
                    raise ValueError("请检查范围边界")
                _text(edge.get("literal"), "边界标记")
                _integer(edge.get("occurrence", 0), "出现位置")


def _validate_injection(cfg: dict[str, Any]) -> None:
    _choice(cfg.get("position"), POSITIONS, "注入位置")
    _choice(cfg.get("schedule", "always"), {"always", "daily"}, "注入频率")
    _text(cfg.get("template"), "注入内容")
    if cfg.get("ephemeral") and cfg["position"] != "message_end":
        raise ValueError("只有附加到用户消息末尾的内容可以仅本轮有效")
    when = cfg.get("when", {})
    if not isinstance(when, dict):
        raise ValueError("请检查注入条件")
    _choice(when.get("chat", "any"), {"any", "private", "group"}, "会话类型")
    for key in ("user_ids", "group_ids"):
        if key in when and not isinstance(when[key], list):
            raise ValueError("用户和群白名单必须是列表")
    if when.get("message_regex"):
        _regex(when["message_regex"])


def _validate_action(mid: str, cfg: dict[str, Any]) -> None:
    if mid == "inject":
        _validate_injection(cfg)
    elif mid == "locate":
        _validate_location(cfg)
    elif mid in {"replace", "delete"}:
        old = _text(cfg.get("from"), "查找内容")
        if _integer(cfg.get("count", 0), "替换次数") > 2_000_000:
            raise ValueError("替换次数过大")
        if mid == "replace" and cfg.get("regex"):
            _regex(old, cfg.get("regex_flags"), str(cfg.get("to", "")))
    elif mid in {"append", "prepend"}:
        _text(cfg.get("text" if mid == "append" else "prefix"), "要添加的内容")
    elif mid == "template":
        _text(cfg.get("template"), "模板")
    elif mid == "trim":
        _choice(cfg.get("mode", "both"), {"left", "right", "both", "spaces", "lines"}, "清理方式")
    elif mid == "split":
        mode = cfg.get("mode", "paragraph")
        _choice(mode, {"line", "paragraph", "length", "regex"}, "分段方式")
        if mode == "length":
            _integer(cfg.get("size", 500), "每段字数", 1)
        if mode == "regex":
            _regex(cfg.get("pattern"))
    elif mid == "merge":
        _choice(cfg.get("mode", "newline"), {"newline", "concat", "forward"}, "合并方式")
        if cfg.get("mode", "newline") == "newline":
            if _integer(cfg.get("blank_lines", 0), "间隔空行数") > 100:
                raise ValueError("间隔空行数不能超过 100")
        if not 0.1 <= _number(cfg.get("seconds", 3), "等待秒数") <= 300:
            raise ValueError("等待时间应在 0.1 到 300 秒之间")
        if "end_conditions" in cfg:
            try:
                validate_conditions(cfg["end_conditions"], "outbound")
            except ValueError as exc:
                raise ValueError(f"结束合并条件 · {exc}") from exc
    elif mid == "marker":
        _text(cfg.get("literal"), "标记")
        _choice(cfg.get("action", "split"), {"split", "block", "delete", "replace"}, "标记动作")
    elif mid == "render_image":
        url = urlsplit(_text(cfg.get("url"), "渲染地址").strip())
        if url.scheme not in {"http", "https"} or not url.hostname or "{" in url.netloc:
            raise ValueError("请填写固定主机的 HTTP 或 HTTPS 地址")
        method = str(cfg.get("method", "GET")).upper()
        _choice(method, {"GET", "POST", "POST_JSON"}, "请求方式")
        if method != "GET" and cfg.get("body_json"):
            try:
                json.loads(cfg["body_json"])
            except (TypeError, ValueError) as exc:
                raise ValueError("请求体需要有效的 JSON，请把 {{text}} 放在引号内") from exc
        if _number(cfg.get("timeout_s", 15), "超时秒数") <= 0:
            raise ValueError("超时秒数必须大于零")
    elif mid == "guard":
        op = cfg.get("op", "")
        _choice(op, GUARDS | {""}, "判断方式")
        if op.startswith("regex"):
            _regex(cfg.get("pattern") or cfg.get("regex"), cfg.get("regex_flags"))
        elif cfg.get("regex") or cfg.get("date_regex"):
            _regex(cfg.get("regex") or cfg.get("date_regex"), cfg.get("regex_flags"))
        if op.startswith(("length_", "number_")):
            _number(cfg.get("value", 0), "比较值")
        elif op.endswith("_days"):
            if not 0 <= _number(cfg.get("days", 7), "天数") <= 999999999:
                raise ValueError("天数超出范围")
        elif op.endswith("_at"):
            anchor = cfg.get("at") or cfg.get("anchor") or cfg.get("value")
            try:
                datetime.strptime(anchor, cfg.get("format") or cfg.get("date_format") or "%Y-%m-%d")
            except (TypeError, ValueError) as exc:
                raise ValueError("比较日期与日期格式不匹配") from exc


def validate_rule(rule: dict[str, Any]) -> None:
    """Validate one complete rule before it can affect any message."""
    _text(rule.get("id"), "规则标识")
    target = rule.get("target", "outbound")
    _choice(target, {"outbound", "llm_request"}, "规则分类")
    _integer(rule.get("priority", 0), "优先级", None)
    if "name" in rule and (not isinstance(rule["name"], str) or not rule["name"].strip()):
        raise ValueError("请填写规则名称")
    for key in ("enabled", "stop", "defer_daily"):
        if key in rule and not isinstance(rule[key], bool):
            raise ValueError(f"{key} 必须为布尔值")
    limits = rule.get("limits") or {}
    if not isinstance(limits, dict):
        raise ValueError("请检查执行限制")
    for key in ("max_matches", "max_message_length"):
        _integer(limits.get(key, 0), "执行限制")
    if "conditions" in rule:
        validate_conditions(rule["conditions"], target)
    pipeline = rule.get("pipeline", [])
    if not isinstance(pipeline, list):
        raise ValueError("动作必须是列表")
    if not pipeline or all(isinstance(s, dict) and s.get("id") in SCOPES for s in pipeline):
        raise ValueError("请至少添加一个动作")
    labels: set[str] = set()
    daily_ids: set[str] = set()
    for index, step in enumerate(pipeline):
        try:
            if not isinstance(step, dict) or not isinstance(step.get("config", {}), dict):
                raise ValueError("动作配置必须是对象")
            if "enabled" in step and not isinstance(step["enabled"], bool):
                raise ValueError("动作启用状态无效")
            mid = step.get("id")
            _choice(mid, OUTBOUND if target == "outbound" else REQUEST, "动作类型")
            label = _text(step.get("label") or f"s{index + 1}", "动作标识")
            if label in labels:
                raise ValueError(f"动作标识「{label}」重复")
            labels.add(label)
            if not step.get("enabled", True):
                continue
            cfg = step.get("config", {})
            if "conditions" in step:
                validate_conditions(step["conditions"], target)
            if target == "llm_request" and (mid in TEXT_MODULES or mid == "locate"):
                _choice(cfg.get("field", "prompt"), {"prompt", "system_prompt"}, "改写对象")
            _validate_action(mid, cfg)
            if mid == "inject" and cfg.get("schedule") == "daily":
                key = str(cfg.get("state_id") or label)
                if key in daily_ids:
                    raise ValueError("每日计次标识重复，请重新添加此动作")
                daily_ids.add(key)
            if mid == "guard":
                destinations = set()
                for i in range(index + 1, len(pipeline)):
                    candidate = pipeline[i]
                    if not isinstance(candidate, dict) or candidate.get("id") in SCOPES:
                        break
                    destinations.add(candidate.get("label") or f"s{i + 1}")
                for branch in ("when_true", "when_false"):
                    outcome = cfg.get(branch, "pass")
                    _choice(outcome, {"pass", "goto", "block", "halt"}, "分支动作")
                    if outcome == "goto" and cfg.get(f"{branch}_goto") not in destinations:
                        raise ValueError("跳转目标必须是当前范围内的后续动作")
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"动作 {index + 1} · {exc}") from exc


def validate_rules(doc: dict[str, Any], *, allow_drafts: bool = False) -> None:
    """Report the rule and step that need attention in the editor."""
    if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
        raise ValueError("规则文件需要包含 rules 列表")
    ids: set[str] = set()
    for index, rule in enumerate(doc["rules"], 1):
        if not isinstance(rule, dict):
            raise ValueError(f"第 {index} 条规则必须是对象")
        try:
            rid = _text(rule.get("id"), "规则标识")
            if not rid.strip() or rid in ids:
                raise ValueError("规则标识不能为空或重复")
            ids.add(rid)
            if allow_drafts and rule.get("enabled") is False:
                _choice(rule.get("target", "outbound"), {"outbound", "llm_request"}, "规则分类")
                _integer(rule.get("priority", 0), "优先级", None)
                continue
            validate_rule(rule)
        except (TypeError, ValueError, OverflowError) as exc:
            name = rule.get("name") or rule.get("id") or f"第 {index} 条规则"
            raise ValueError(f"「{name}」· {exc}") from exc


def injection_conditions(when: dict[str, Any]) -> dict[str, Any] | None:
    """Translate a legacy injection filter to the common expression format."""
    items = []
    if when.get("chat", "any") != "any":
        items.append({"field": "chat", "op": "equals", "value": when["chat"]})
    for key, field in (("group_ids", "group_id"), ("user_ids", "user_id")):
        ids = [str(v).strip() for v in when.get(key, []) if str(v).strip()]
        if ids:
            items.append({"field": field, "op": "one_of", "value": ids})
    for key, op in (("message_contains", "contains"), ("message_regex", "regex")):
        if when.get(key):
            items.append({"field": "original", "op": op, "value": str(when[key])})
    return {"mode": "all", "items": items} if items else None
