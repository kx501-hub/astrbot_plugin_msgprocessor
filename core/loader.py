"""Storage boundary shared by the AstrBot entry point and the Pages editor."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .rules import SCHEMA_VERSION, SCOPES, injection_conditions, validate_rule, validate_rules

logger = logging.getLogger(__name__)


def load_rules_from_path(path: Path | str) -> dict[str, Any]:
    """Load a document and expose old filters as ordinary, editable conditions."""
    doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
        raise ValueError("规则文件需要包含 rules 列表")
    version = doc.get("schema_version", 5)
    if type(version) is not int or version > SCHEMA_VERSION:
        raise ValueError("规则文件版本无法识别，请更新插件后再打开")
    validate_structure(doc)
    for rule in doc["rules"]:
        pipeline = rule.get("pipeline", [])
        if any(step["id"] == "mention" for step in pipeline):
            # Keep implicit labels and jump destinations stable across removal.
            targets = {
                step.get("config", {}).get(key)
                for step in pipeline if step["id"] == "guard"
                for key in ("when_true_goto", "when_false_goto")
                if isinstance(step.get("config", {}).get(key), str)
            }
            retained = []
            for index, step in enumerate(pipeline, 1):
                step["label"] = step.get("label") or f"s{index}"
                if step["id"] != "mention":
                    retained.append(step)
                elif step["label"] in targets:
                    retained.append({"id": "noop", "label": step["label"], "config": {}})
            if all(step["id"] in SCOPES for step in retained):
                rule["enabled"] = False
            rule["pipeline"] = retained
        for step in rule.get("pipeline", []):
            if step.get("id") != "inject":
                continue
            cfg = step.get("config", {})
            if version < SCHEMA_VERSION and cfg.get("schedule") == "daily":
                rule.setdefault("defer_daily", True)
            when = cfg.get("when")
            if isinstance(when, dict) and all(
                isinstance(when.get(k, []), list) for k in ("group_ids", "user_ids")
            ):
                legacy = injection_conditions(when)
                if legacy:
                    if step.get("conditions"):
                        legacy = {"mode": "all", "items": [legacy, step["conditions"]]}
                    step["conditions"] = legacy
                del cfg["when"]
    return {**doc, "schema_version": SCHEMA_VERSION}


def validate_structure(doc: dict[str, Any]) -> None:
    """Ensure incomplete drafts are still safe to open in the editor."""
    def check_node(node: Any, depth: int = 0) -> None:
        if not isinstance(node, dict) or depth > 6:
            raise ValueError("条件结构不完整或嵌套过深")
        if "items" in node:
            if not isinstance(node["items"], list):
                raise ValueError("条件组需要条件列表")
            for item in node["items"]:
                check_node(item, depth + 1)
        elif not isinstance(node.get("field"), str) or not isinstance(node.get("op"), str):
            raise ValueError("条件缺少字段或判断方式")

    for i, rule in enumerate(doc["rules"], 1):
        if not isinstance(rule, dict) or not isinstance(rule.get("pipeline", []), list):
            raise ValueError(f"第 {i} 条规则的结构不完整")
        if not isinstance(rule.get("id"), str) or not isinstance(rule.get("name", ""), str):
            raise ValueError(f"第 {i} 条规则的名称或标识无效")
        if "conditions" in rule:
            check_node(rule["conditions"])
        for j, step in enumerate(rule.get("pipeline", []), 1):
            if (not isinstance(step, dict) or not isinstance(step.get("id"), str)
                    or not isinstance(step.get("config", {}), dict)):
                raise ValueError(f"第 {i} 条规则的动作 {j} 结构不完整")
            if "conditions" in step:
                check_node(step["conditions"])


class RuleStore:
    """Keep a usable runtime snapshot while retaining editable drafts on disk."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._revision = ""
        self._active: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "rules": []}

    def revision(self) -> str:
        """Return a lightweight conflict token for concurrent editors."""
        stat = self.path.stat()
        return f"{stat.st_mtime_ns}-{stat.st_size}"

    def active(self) -> dict[str, Any]:
        """Refresh on file changes and isolate invalid rules from healthy ones."""
        try:
            revision = self.revision()
            if self._revision == revision:
                return self._active
            self._revision = revision
            doc = load_rules_from_path(self.path)
        except FileNotFoundError:
            if self._revision != "missing":
                logger.warning("MsgProcessor: rules file is missing, keeping previous snapshot")
                self._revision = "missing"
            return self._active
        except (ValueError, OSError, TypeError, RecursionError):
            logger.exception("MsgProcessor: could not reload rules, keeping previous snapshot")
            return self._active
        rules = []
        ids = set()
        for rule in doc["rules"]:
            if not rule.get("enabled", True):
                continue
            try:
                validate_rule(rule)
                if rule["id"] in ids:
                    raise ValueError("Duplicate rule ID")
            except (ValueError, TypeError, OverflowError):
                logger.exception("MsgProcessor: ignoring invalid rule %s", rule.get("id"))
                continue
            ids.add(rule["id"])
            rules.append(rule)
        self._active = {**doc, "rules": rules}
        return self._active

    def read(self) -> dict[str, Any]:
        """Return the editable document, including disabled and incomplete rules."""
        revision = self.revision()
        return {**load_rules_from_path(self.path), "revision": revision}

    def save(self, doc: dict[str, Any], revision: str | None) -> str:
        """Validate, reject a stale edit and replace the document atomically."""
        validate_structure(doc)
        validate_rules(doc, allow_drafts=True)
        if revision is not None and revision != self.revision():
            raise FileExistsError("规则已在其他页面或文件中修改，请保留当前草稿并重新加载")
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)
        self._revision = ""
        return self.revision()
