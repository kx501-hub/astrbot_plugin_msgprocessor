# -*- coding: utf-8 -*-
"""领域模型：区间、命中、流水线上下文。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Span:
    """半开区间 [start, end)，相对整条消息的字符下标。"""

    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError(f"invalid span: {self.start} > {self.end}")


@dataclass
class MatchHit:
    """主匹配的一次命中；``region_text`` 为内层模块处理的命中段。"""

    span: Span
    region_span: Span
    region_text: str
    groups: tuple[str, ...] = ()


@dataclass
class ProcessingContext:
    message: str
    rule_id: str
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModuleResult:
    text: str
    # 为 True 时拦截本条待发消息（不发送）
    drop: bool = False
    # 为 True 时终止本条规则的后续 pipeline 步骤（不拦截发送）
    halt: bool = False
    # 非空时跳转到同段 pipeline 内步骤 label
    goto: str | None = None
    # 非空时表示将命中段拆为多条消息；text 为拆分后首段（供未感知拆分的调用方回退）
    split_parts: list[str] | None = None


@dataclass(frozen=True)
class Mention:
    """A verified platform target bound to a range in a plain message."""

    start: int
    end: int
    user_id: str
    name: str

    def shift(self, offset: int) -> Mention:
        return Mention(self.start + offset, self.end + offset, self.user_id, self.name)


@dataclass(frozen=True)
class ProcessSegment:
    """One outgoing batch with optional native mentions."""

    text: str
    type: str = "plain"
    mentions: tuple[Mention, ...] = ()

    def slice(self, start: int, end: int) -> ProcessSegment:
        return ProcessSegment(
            self.text[start:end],
            mentions=tuple(m.shift(-start) for m in self.mentions if start <= m.start and m.end <= end),
        )

    def rewrite(self, text: str) -> ProcessSegment:
        """Keep mentions only in unchanged ranges after a text operation."""
        if text == self.text:
            return self
        if not self.mentions:
            return ProcessSegment(text)
        start = 0
        shorter = min(len(text), len(self.text))
        while start < shorter and text[start] == self.text[start]:
            start += 1
        end = 0
        while end < shorter - start and text[-end - 1] == self.text[-end - 1]:
            end += 1
        delta = len(text) - len(self.text)
        return ProcessSegment(text, mentions=tuple(
            m if m.end <= start else m.shift(delta) for m in self.mentions
            if m.end <= start or m.start >= len(self.text) - end
        ))


@dataclass(frozen=True)
class ProcessEffect:
    """结构性或可见的处理效果，供测试区展示。"""

    kind: str
    rule_id: str = ""
    detail: str = ""
    step: str = ""


@dataclass
class ProcessResult:
    input: str
    segments: list[ProcessSegment]
    effects: list[ProcessEffect] = field(default_factory=list)
    dropped: bool = False

    @property
    def unchanged(self) -> bool:
        return not self.dropped and self.segments == [ProcessSegment(self.input)]

    def to_legacy_output(self) -> str | list[str] | None:
        if self.dropped:
            return None
        texts = [s.text for s in self.segments]
        if not texts:
            return ""
        if len(texts) == 1:
            return texts[0]
        return texts

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "input": self.input,
            "segments": [{"type": s.type, "text": s.text} for s in self.segments],
            "effects": [
                {"kind": e.kind, "rule_id": e.rule_id, "detail": e.detail, "step": e.step} for e in self.effects
            ],
            "unchanged": self.unchanged,
            "dropped": self.dropped,
            "output": self.to_legacy_output(),
        }
