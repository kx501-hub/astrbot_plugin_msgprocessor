"""Public sync and async adapters for the same rule interpreter."""

from __future__ import annotations

from collections.abc import Awaitable, Generator
from typing import Any

from .context import MessageContext, selected_rules
from .models import ProcessResult, ProcessSegment
from .steps import Branch, Budget, Execution, apply_rule, offline, sections

ProcessOutput = str | list[str] | None


def _execute(
    doc: dict[str, Any],
    message: str,
    meta: dict[str, Any],
    rule_ids: list[str] | None,
    *,
    live: bool,
) -> Generator[Awaitable[Any], Any, ProcessResult]:
    context = meta.get("context") or MessageContext(source="llm")
    result = ProcessResult(message, [])
    run = Execution(
        context.variables(message, meta.get("now")), meta, live,
        None if live else result.effects, meta.get("budget") or Budget(),
    )
    components_only = not message and bool(context.components) and "Plain" not in context.components.split(",")
    pending = [Branch(ProcessSegment(message, "components" if components_only else "plain"))]
    for rule in selected_rules(doc, "outbound", rule_ids):
        if not pending or all(branch.stopped for branch in pending):
            break
        groups = sections(rule.get("pipeline", []))
        output = []
        for branch in pending:
            if branch.stopped:
                output.append(branch)
            else:
                parts = yield from apply_rule(branch.segment, rule, groups, run)
                output.extend(parts)
        pending = output
    result.segments = [
        branch.segment for branch in pending
        if branch.segment.type != "plain" or branch.segment.text.strip()
    ]
    result.dropped = not result.segments and bool(message.strip())
    return result


def process_message(
    rules_doc: dict[str, Any],
    message: str,
    *,
    meta: dict[str, Any] | None = None,
    rule_ids: list[str] | None = None,
) -> ProcessResult:
    """Process a preview synchronously, with no network or host callbacks."""
    return offline(_execute(rules_doc, message, meta or {}, rule_ids, live=False))


async def process_message_async(
    rules_doc: dict[str, Any],
    message: str,
    *,
    meta: dict[str, Any] | None = None,
    rule_ids: list[str] | None = None,
) -> ProcessResult:
    """Drive the shared pipeline and await external modules in execution order."""
    pipeline = _execute(rules_doc, message, meta or {}, rule_ids, live=True)
    value = None
    try:
        while True:
            try:
                operation = pipeline.send(value)
            except StopIteration as finished:
                return finished.value
            value = await operation
    finally:
        pipeline.close()


def process_text(
    rules_doc: dict[str, Any],
    message: str,
    *,
    meta: dict[str, Any] | None = None,
    rule_ids: list[str] | None = None,
) -> ProcessOutput:
    return process_message(rules_doc, message, meta=meta, rule_ids=rule_ids).to_legacy_output() or ""


async def process_text_async(
    rules_doc: dict[str, Any],
    message: str,
    *,
    meta: dict[str, Any] | None = None,
    rule_ids: list[str] | None = None,
) -> ProcessOutput:
    result = await process_message_async(rules_doc, message, meta=meta, rule_ids=rule_ids)
    legacy = result.to_legacy_output()
    return legacy if legacy is not None else ""


def process_with_rules(rules_doc: dict[str, Any], message: str, *, meta: dict[str, Any]) -> ProcessOutput:
    return process_text(rules_doc, message, meta=meta)


async def process_with_rules_async(rules_doc: dict[str, Any], message: str, *, meta: dict[str, Any]) -> ProcessOutput:
    return await process_text_async(rules_doc, message, meta=meta)
