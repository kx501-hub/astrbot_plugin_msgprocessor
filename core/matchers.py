# -*- coding: utf-8 -*-
"""locate 步骤的定位器：regex / simple / anchor_slice / marker。"""
from __future__ import annotations

import re
from .conditions import regex_flags
from typing import Any

from .models import MatchHit, Span
from .markers import scan_literal_spans
from .window import resolve_window


def _match_hit_plain(slice_text: str, rs: int, re_: int, global_offset: int) -> MatchHit:
    lo, hi = global_offset + rs, global_offset + re_
    sp = Span(lo, hi)
    return MatchHit(span=sp, region_span=sp, region_text=slice_text[rs:re_], groups=())


def find_hits_regex(
    slice_text: str,
    global_offset: int,
    pattern: str,
    flags: list[str] | None,
    region_cfg: dict[str, Any] | None,
    *,
    max_matches: int,
) -> list[MatchHit]:
    rx = re.compile(pattern, regex_flags(flags))
    hits: list[MatchHit] = []
    unlimited = max_matches <= 0
    for m in rx.finditer(slice_text):
        if (not unlimited) and len(hits) >= max_matches:
            break
        kind = (region_cfg or {}).get("kind", "match")
        if kind == "group":
            g = region_cfg.get("name") or region_cfg.get("index", 0)
            if not region_cfg.get("name"):
                g = int(g)
            rs, re_ = m.span(g)
        else:
            rs, re_ = m.span()
        if rs < 0:
            continue
        rel = Span(rs, re_)
        glob = Span(global_offset + rel.start, global_offset + rel.end)
        region_text = slice_text[rs:re_]
        hits.append(
            MatchHit(
                span=Span(global_offset + m.start(), global_offset + m.end()),
                region_span=glob,
                region_text=region_text,
                groups=m.groups(),
            )
        )
    return hits


def find_hits_simple(
    slice_text: str,
    global_offset: int,
    cfg: dict[str, Any],
    *,
    max_matches: int,
) -> list[MatchHit]:
    op = (cfg.get("op") or "contains").lower()
    value = cfg.get("value")
    if not isinstance(value, str) or not value:
        return []
    ignore_case = bool(cfg.get("ignore_case", False))
    hay = slice_text.lower() if ignore_case else slice_text
    needle = value.lower() if ignore_case else value
    hits: list[MatchHit] = []
    unlimited = max_matches <= 0

    def add(rs: int, re_: int) -> None:
        if (not unlimited) and len(hits) >= max_matches:
            return
        hits.append(_match_hit_plain(slice_text, rs, re_, global_offset))

    if op == "equals":
        if hay == needle:
            add(0, len(slice_text))
        return hits
    if op == "startswith":
        if hay.startswith(needle):
            add(0, len(value))
        return hits
    if op == "endswith":
        if hay.endswith(needle):
            add(len(slice_text) - len(value), len(slice_text))
        return hits
    if op == "contains":
        pos = 0
        while pos <= len(slice_text):
            idx = hay.find(needle, pos)
            if idx < 0:
                break
            add(idx, idx + len(value))
            pos = idx + max(1, len(value))
            if (not unlimited) and len(hits) >= max_matches:
                break
        return hits
    if op == "not_contains":
        if not needle:
            return hits
        if needle not in hay:
            add(0, len(slice_text))
        return hits
    return hits


def find_hits_marker(
    slice_text: str,
    global_offset: int,
    matcher_cfg: dict[str, Any],
    *,
    max_matches: int,
) -> list[MatchHit]:
    """每个字面量标记出现位置为一次命中；cfg 含 literal。"""
    spans = scan_literal_spans(slice_text, matcher_cfg)
    if not spans:
        return []
    unlimited = max_matches <= 0
    hits: list[MatchHit] = []
    for span in spans:
        if (not unlimited) and len(hits) >= max_matches:
            break
        hits.append(_match_hit_plain(slice_text, span.start, span.end, global_offset))
    return hits


def find_hits_anchor_slice(
    slice_text: str,
    global_offset: int,
    matcher_cfg: dict[str, Any],
    *,
    max_matches: int,
) -> list[MatchHit]:
    """锚点间整段内容作为单次命中；cfg 含 start/end（与 window 同形）。"""
    wspan = resolve_window(slice_text, matcher_cfg)
    if wspan is None:
        return []
    wstart, wend = wspan.start, wspan.end
    # 0/负数表示无限，anchor_slice 仅产生命中 1 次，所以无限与否都允许
    if wstart >= wend:
        return []
    return [_match_hit_plain(slice_text, wstart, wend, global_offset)]


def find_hits(
    slice_text: str,
    global_offset: int,
    matcher_cfg: dict[str, Any],
    region_cfg: dict[str, Any] | None,
    *,
    max_matches: int,
) -> list[MatchHit]:
    mtype = (matcher_cfg.get("type") or "regex").lower()
    if mtype == "marker":
        return find_hits_marker(
            slice_text,
            global_offset,
            matcher_cfg,
            max_matches=max_matches,
        )
    if mtype == "anchor_slice":
        return find_hits_anchor_slice(
            slice_text,
            global_offset,
            matcher_cfg,
            max_matches=max_matches,
        )
    if mtype == "regex":
        return find_hits_regex(
            slice_text,
            global_offset,
            matcher_cfg.get("pattern") or "",
            matcher_cfg.get("flags"),
            region_cfg,
            max_matches=max_matches,
        )
    if mtype == "simple":
        return find_hits_simple(
            slice_text,
            global_offset,
            matcher_cfg,
            max_matches=max_matches,
        )
    return []
