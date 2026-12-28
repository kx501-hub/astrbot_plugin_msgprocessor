"""Timed delivery of matching AstrBot messages within one conversation."""

from __future__ import annotations

import asyncio
import contextvars
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Node, Nodes, Plain

from .core.models import MergePlan

Send = Callable[[MessageChain], Awaitable[bool | None]]
Key = tuple[str, str, str, str]
MAX_MESSAGES = 100


@dataclass
class _Window:
    plan: MergePlan
    send: Send
    timer: asyncio.TimerHandle
    messages: list[MessageChain] = field(default_factory=list)


def _compose(
    messages: list[MessageChain], mode: str, bot_id: str, blank_lines: int = 0,
) -> MessageChain:
    first = messages[0]
    if mode == "forward":
        nodes: list[Node] = []
        for message in messages:
            if len(message.chain) == 1 and isinstance(message.chain[0], Nodes):
                nodes.extend(message.chain[0].nodes)
            elif len(message.chain) == 1 and isinstance(message.chain[0], Node):
                nodes.append(message.chain[0])
            else:
                nodes.append(Node(name="机器人", uin=bot_id or "0", content=message.chain))
        return first.derive([Nodes(nodes)])
    if len(messages) == 1:
        return first

    # Some adapters drop whitespace-only components. Join adjacent text first.
    components: list[Any] = []
    text: list[str] = []
    separator = "\n" * (blank_lines + 1) if mode == "newline" else ""
    for index, message in enumerate(messages):
        if index and separator:
            text.append(separator)
        # Normalize only the bordering text, even when it spans several Plain items.
        start = 0
        chain = message.chain
        for end in range(len(chain) + 1):
            if end < len(chain) and isinstance(chain[end], Plain):
                continue
            if start < end:
                value = "".join(item.text for item in chain[start:end])
                if separator and index and start == 0:
                    value = re.sub(r"\A\s*[\r\n]", "", value)
                if separator and index < len(messages) - 1 and end == len(chain):
                    value = value.rstrip()
                if value:
                    text.append(value)
            if end == len(chain):
                break
            if text:
                components.append(Plain("".join(text)))
                text.clear()
            components.append(chain[end])
            start = end + 1
    if text:
        components.append(Plain("".join(text)))
    return first.derive(components)


class MergeQueue:
    """Each window has one fixed deadline. Only detached windows perform I/O."""

    def __init__(self) -> None:
        self._windows: dict[Key, _Window] = {}
        self._sending: dict[Key, asyncio.Task[None]] = {}

    def add(
        self, umo: str, bot_id: str, plan: MergePlan, message: MessageChain, send: Send,
    ) -> None:
        """Accept a prepared batch without blocking subsequent messages."""
        key = (umo, bot_id, plan.rule_id, plan.label)
        loop = asyncio.get_running_loop()
        window = self._windows.get(key)
        if window and (
            window.timer.when() <= loop.time()
            or window.plan.mode != plan.mode or window.plan.seconds != plan.seconds
            or window.plan.blank_lines != plan.blank_lines
        ):
            self._flush(key)
            window = None
        if window is None:
            timer = loop.call_later(plan.seconds, self._flush, key, context=contextvars.Context())
            window = self._windows[key] = _Window(plan, send, timer)
        window.messages.append(message)
        if plan.finish or len(window.messages) >= MAX_MESSAGES:
            self._flush(key)

    def _flush(self, key: Key) -> None:
        window = self._windows.pop(key)
        window.timer.cancel()
        previous = self._sending.get(key)

        async def deliver() -> None:
            try:
                if previous:
                    await previous
                message = _compose(window.messages, window.plan.mode, key[1], window.plan.blank_lines)
                if await window.send(message) is False:
                    logger.warning("MsgProcessor: no route for merged messages in rule %s", key[2])
            except Exception:
                logger.exception("MsgProcessor: merged delivery failed in rule %s", key[2])
            finally:
                if self._sending.get(key) is asyncio.current_task():
                    del self._sending[key]

        self._sending[key] = asyncio.create_task(deliver(), context=contextvars.Context())

    async def close(self) -> None:
        """Flush pending messages before the plugin is unloaded."""
        for key in list(self._windows):
            self._flush(key)
        if self._sending:
            await asyncio.gather(*self._sending.values(), return_exceptions=True)
