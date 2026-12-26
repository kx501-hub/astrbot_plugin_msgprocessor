"""AstrBot message components and ordered delivery of outgoing batches."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any

from astrbot.api import logger as ab_logger
from astrbot.api.event import AstrMessageEvent, MessageChain
from astrbot.api.message_components import At, Image, Plain
from astrbot.api.star import Context
from astrbot.core.platform.message_session import MessageSession
from astrbot.core.platform.message_type import MessageType

from .core.context import MessageContext
from .core.engine import process_message_async
from .core.models import Mention
from .core.steps import Budget
from .core.outbound import parse_delay_policy, plain_char_count, send_follow_ups

_EXTRA_PENDING = "_mp_pending_batches"


def _has_content(batch: list[Any]) -> bool:
    return any(not isinstance(item, Plain) or item.text.strip() for item in batch)


def _component_types(chain: list[Any]) -> str:
    return ",".join(sorted({
        str(getattr(item.type, "value", item.type)) for item in chain if hasattr(item, "type")
    }))


def event_context(event: AstrMessageEvent, context: Context, source: str) -> MessageContext:
    """Read the actual sender and chat, including the original incoming text."""
    umo = event.unified_msg_origin
    return MessageContext(
        source=source,
        components=_component_types(event.get_messages()) if source == "request" else "",
        user_id=str(event.get_sender_id() or ""),
        user_nickname=str(event.get_sender_name() or event.get_sender_id() or ""),
        group_id=str(event.get_group_id() or ""),
        self_id=str(event.get_self_id() or ""),
        session_id=str(event.get_session_id() or ""),
        umo=str(umo),
        incoming=str(event.get_message_str() or ""),
        platform=str(event.get_platform_name() or ""),
        platform_id=str(event.get_platform_id() or ""),
        timezone=str(context.get_config(umo=umo).get("timezone") or "Asia/Shanghai"),
        chat="private" if event.is_private_chat() else "group" if event.get_group_id() else "other",
    )


def _image_from_base64(b64: str) -> Any:
    try:
        return Image.fromBase64(b64)
    except Exception:
        return Plain("[image]")


class Delivery:
    """Manage the shared plugin context's outgoing hook for one plugin lifetime."""

    def __init__(
        self,
        context: Context,
        config: dict[str, Any],
        rules: Callable[[], dict[str, Any]],
        metadata: Callable[..., dict[str, Any]],
    ) -> None:
        self.context = context
        self.config = config
        self.rules = rules
        self.metadata = metadata
        self.active = True
        self._previous = vars(context).get("send_message")
        self._send = context.send_message
        self._hook = self._send_message
        context.send_message = self._hook

    def close(self) -> None:
        """Leave any wrappers installed by other plugins in place."""
        self.active = False
        if self.context.send_message is self._hook:
            if self._previous is None:
                del self.context.send_message
            else:
                self.context.send_message = self._previous

    async def _send_message(
        self, session: str | MessageSession, message_chain: MessageChain
    ) -> bool:
        if not self.active or not self.config.get("process_messages", True) or not message_chain.chain:
            return await self._send(session, message_chain)
        try:
            batches = await self._split_chain(
                message_chain.chain, self.rules(), self.metadata(proactive_umo=str(session)),
                session=session,
            )
            delay = parse_delay_policy(self.config)
        except Exception:
            ab_logger.exception("MsgProcessor: could not prepare proactive message")
            return await self._send(session, message_chain)

        # Once delivery starts, never retry an earlier batch on a later failure.
        if not batches:
            return True
        if not await self._send(session, message_chain.derive(batches[0])):
            return False

        async def send_one(batch: list[Any]) -> bool:
            return await self._send(session, message_chain.derive(batch))

        return await send_follow_ups(
            batches[1:], send_one=send_one, delay=delay, char_count=plain_char_count
        )

    async def decorate(self, event: AstrMessageEvent) -> None:
        """Replace the reply only after every component has been processed."""
        result = event.get_result()
        if not self.config.get("process_messages", True) or not result or not result.chain:
            return
        event.set_extra(_EXTRA_PENDING, None)
        batches = await self._split_chain(result.chain, self.rules(), self.metadata(event), event=event)
        result.chain[:] = batches[0] if batches else []
        if len(batches) > 1:
            event.set_extra(_EXTRA_PENDING, [result.derive(batch) for batch in batches[1:]])

    async def after_sent(self, event: AstrMessageEvent) -> None:
        """Take pending batches once, before sending any follow-up."""
        pending = event.get_extra(_EXTRA_PENDING)
        if not pending:
            return
        event.set_extra(_EXTRA_PENDING, None)
        await send_follow_ups(
            pending, send_one=event.send, delay=parse_delay_policy(self.config),
            char_count=lambda message: plain_char_count(message.chain),
        )

    async def _mention_targets(
        self,
        *,
        event: AstrMessageEvent | None,
        session: str | MessageSession | None,
    ) -> dict[str, str | None]:
        """Fetch unambiguous OneBot group member names."""
        try:
            routing: dict[str, Any] = {}
            if event is not None:
                if event.get_platform_name() != "aiocqhttp" or not event.get_group_id():
                    return {}
                group_id = event.get_group_id()
                bot = event.bot
                if event.get_self_id():
                    routing["self_id"] = event.get_self_id()
            else:
                if session is None:
                    return {}
                target = MessageSession.from_str(session) if isinstance(session, str) else session
                if target.message_type != MessageType.GROUP_MESSAGE:
                    return {}
                platform = self.context.get_platform_inst(target.platform_id)
                if platform is None or platform.meta().name != "aiocqhttp":
                    return {}
                bot = platform.get_client()
                # Isolated OneBot sessions suffix the group ID.
                group_id = target.session_id.split("_")[-1]
            members = await asyncio.wait_for(
                bot.call_action("get_group_member_list", group_id=int(group_id), **routing),
                timeout=10,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            ab_logger.warning("MsgProcessor: failed to resolve mentions, keeping text: %s", exc)
            return {}

        if not isinstance(members, list):
            return {}
        names: dict[str, set[str]] = {}
        for member in members:
            if not isinstance(member, dict) or member.get("user_id") is None:
                continue
            user_id = str(member["user_id"])
            if not user_id.isdigit():
                continue
            for key in ("nickname", "card"):
                name = member.get(key)
                if isinstance(name, str) and name.strip():
                    names.setdefault(name, set()).add(user_id)
        return {
            name: next(iter(ids)) if len(ids) == 1 else None
            for name, ids in names.items()
        }

    async def _split_chain(
        self,
        chain: list[Any],
        doc: dict[str, Any],
        meta: dict[str, Any],
        *,
        event: AstrMessageEvent | None = None,
        session: str | MessageSession | None = None,
    ) -> list[list[Any]]:
        if not any(rule.get("target", "outbound") == "outbound" for rule in doc["rules"]):
            return [chain.copy()]
        batches: list[list[Any]] = [[]]
        targets: dict[str, str | None] | None = None
        mention_pattern: re.Pattern[str] | None = None
        if event is not None:
            source = "llm" if event.get_result().is_llm_result() else "reply"
            context = event_context(event, self.context, source)
        else:
            target = MessageSession.from_str(session) if isinstance(session, str) else session
            platform = self.context.get_platform_inst(target.platform_id)
            name = platform.meta().name if platform else ""
            group = target.message_type == MessageType.GROUP_MESSAGE
            private = target.message_type == MessageType.FRIEND_MESSAGE
            session_id = target.session_id
            group_id = session_id.split("_")[-1] if name == "aiocqhttp" else session_id
            context = MessageContext(
                source="proactive", umo=str(target), session_id=session_id,
                platform_id=target.platform_id, platform=name,
                chat="group" if group else "private" if private else "other",
                group_id=group_id if group else "", user_id=session_id if private else "",
                timezone=str(self.context.get_config(umo=str(target)).get("timezone") or "Asia/Shanghai"),
            )

        context.components = _component_types(chain)

        async def convert_mentions(text: str) -> list[Mention]:
            """Fetch the member list lazily, at most once per chain."""
            nonlocal targets, mention_pattern
            if targets is None:
                targets = await self._mention_targets(event=event, session=session)
                if targets:
                    names = "|".join(
                        re.escape(name) for name in sorted(targets, key=len, reverse=True)
                    )
                    # Require a name boundary after the longest match.
                    mention_pattern = re.compile(
                        r"(?<![A-Za-z0-9_@])@(" + names
                        + r")(?=$|[\s，。！？、；：,.!?;:（）()\[\]{}<>“”‘’\"'@])"
                    )
            if mention_pattern is None:
                return []
            resolved = []
            for match in mention_pattern.finditer(text):
                name = match.group(1)
                user_id = targets.get(name)
                if user_id:
                    resolved.append(Mention(match.start(), match.end(), user_id, name))
            return resolved

        processing_meta = {
            **meta, "mention": convert_mentions, "context": context, "budget": Budget()
        }

        for comp in chain:
            if not isinstance(comp, Plain) or not comp.text:
                batches[-1].append(comp)
                continue

            result = await process_message_async(doc, comp.text, meta=processing_meta)
            if result.dropped:
                continue
            for index, segment in enumerate(result.segments):
                if index:
                    batches.append([])
                if segment.type == "image_base64":
                    batches[-1].append(_image_from_base64(segment.text))
                elif segment.mentions:
                    cursor = 0
                    for mention in segment.mentions:
                        if mention.start > cursor:
                            batches[-1].append(Plain(segment.text[cursor:mention.start]))
                        batches[-1].append(At(qq=mention.user_id, name=mention.name))
                        cursor = mention.end
                    if cursor < len(segment.text):
                        batches[-1].append(Plain(segment.text[cursor:]))
                elif segment.text == comp.text:
                    batches[-1].append(comp)
                elif segment.text:
                    batches[-1].append(Plain(segment.text))

        return [batch for batch in batches if _has_content(batch)]
