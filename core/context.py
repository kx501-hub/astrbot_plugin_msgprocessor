"""Shared rule inputs, time, template variables and preview explanations."""

from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import ProcessEffect

DAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_VARIABLE = re.compile(r"\{\{\s*([a-zA-Z_]\w*)\s*\}\}")


@dataclass
class MessageContext:
    """Metadata available to both rules and templates, without host objects."""

    user_id: str = ""
    user_nickname: str = ""
    group_id: str = ""
    umo: str = ""
    session_id: str = ""
    self_id: str = ""
    timezone: str = "Asia/Shanghai"
    conversation_id: str = ""
    platform: str = ""
    platform_id: str = ""
    incoming: str = ""
    source: str = ""
    chat: str = ""
    components: str = ""

    def variables(self, original: str, now: datetime | None = None) -> dict[str, str]:
        """Resolve session and time values once per message."""
        try:
            tz = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            tz = timezone.utc if self.timezone == "UTC" else timezone(timedelta(hours=8))
        if now is None:
            current = datetime.now(tz)
        elif now.tzinfo is None:
            current = now.replace(tzinfo=tz)
        else:
            current = now.astimezone(tz)
        return {
            **asdict(self),
            "chat": self.chat or ("group" if self.group_id else "private"),
            "original": original,
            "date": current.strftime("%Y-%m-%d"),
            "datetime": current.strftime("%Y-%m-%d %H:%M:%S"),
            "time": current.strftime("%H:%M:%S"),
            "weekday": DAYS[current.weekday()],
            "user": html.escape(self.user_nickname or self.user_id, quote=True),
            "id": html.escape(self.user_id, quote=True),
        }


def render_template(template: str, values: dict[str, str], text: str) -> str:
    """Substitute whitelisted variables once, leaving message content inert."""
    scope = {**values, "text": text}
    prompt = scope.get("prompt", text)
    scope["user_message"] = prompt
    if "content" in template:
        scope["content"] = html.escape(prompt, quote=False)
    return _VARIABLE.sub(lambda match: scope.get(match[1], ""), template)


def selected_rules(
    doc: dict[str, Any], target: str, rule_ids: list[str] | None
) -> list[dict[str, Any]]:
    """Select either enabled rules or an explicit preview selection."""
    rules = (
        rule for rule in doc.get("rules", [])
        if rule.get("target", "outbound") == target
        and (rule["id"] in rule_ids if rule_ids is not None else rule.get("enabled", True))
    )
    return sorted(rules, key=lambda rule: (-int(rule.get("priority", 0)), rule["id"]))


def explain(
    effects: list[ProcessEffect] | None, kind: str, rule_id: str, detail: str,
    step: str = "",
) -> None:
    """Keep preview data bounded independently of the number of matches."""
    if effects is None:
        return
    if len(effects) < 200:
        effects.append(ProcessEffect(kind, rule_id, detail, step))
    elif len(effects) == 200:
        effects.append(ProcessEffect("info", rule_id, "仅展示前 200 条记录"))
