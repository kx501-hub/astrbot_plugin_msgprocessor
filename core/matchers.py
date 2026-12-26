"""Lazy, non-overlapping matches in the original text's coordinate space."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .conditions import regex_flags
from .markers import parse_literal
from .models import MatchHit, Span
from .window import resolve_window


def iter_hits(
    text: str, matcher: dict[str, Any], region: dict[str, Any] | None, *, maximum: int
) -> Iterator[MatchHit]:
    """Yield matches in document order, stopping before scanning unused text."""
    kind = matcher.get("type", "regex")
    group: int | str = 0
    if kind == "anchor_slice":
        window = resolve_window(text, matcher)
        if window and window.start < window.end:
            span = Span(window.start, window.end)
            yield MatchHit(span, span, text[span.start:span.end])
        return
    if kind == "regex":
        pattern = re.compile(matcher["pattern"], regex_flags(matcher.get("flags")))
        if region and region.get("kind") == "group":
            group = region.get("name") or int(region.get("index", 0))
    else:
        value = parse_literal(matcher) if kind == "marker" else matcher.get("value")
        if not value:
            return
        literal = re.escape(value)
        mode = matcher.get("op", "contains") if kind == "simple" else "contains"
        if mode in {"equals", "startswith"}:
            literal = r"\A" + literal
        if mode in {"equals", "endswith"}:
            literal += r"\Z"
        pattern = re.compile(literal, re.I if matcher.get("ignore_case") else 0)
        if mode == "not_contains":
            if not pattern.search(text):
                span = Span(0, len(text))
                yield MatchHit(span, span, text)
            return
    count = cursor = 0
    for match in pattern.finditer(text):
        start, end = match.span(group)
        if start < cursor:
            # Includes optional captures that did not participate.
            continue
        yield MatchHit(Span(*match.span()), Span(start, end), text[start:end], match.groups())
        cursor = end
        count += 1
        if maximum and count >= maximum:
            return
