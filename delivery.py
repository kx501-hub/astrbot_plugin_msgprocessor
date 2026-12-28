"""AstrBot message components and ordered delivery of outgoing batches."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

from astrbot.api import logger as ab_logger
from astrbot.api.event import AstrMessageEvent, MessageChain
from astrbot.api.message_components import Image, Plain, Record
from astrbot.api.star import Context
from astrbot.core.platform.message_session import MessageSession
from astrbot.core.platform.message_type import MessageType

from .core.context import MessageContext
from .core.engine import process_message_async
from .core.models import MergePlan
from .core.outbound import parse_delay_policy, plain_char_count, send_follow_ups
from .core.steps import Budget
from .merging import MergeQueue

_EXTRA_PENDING = "_mp_pending_batches"


@dataclass
class _Batch:
    chain: list[Any] = field(default_factory=list)
    merge: MergePlan | None = None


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
        self._merges = MergeQueue()
        self._previous = vars(context).get("send_message")
        self._send = context.send_message
        self._hook = self._send_message
        context.send_message = self._hook

    async def close(self) -> None:
        """Leave any wrappers installed by other plugins in place."""
        self.active = False
        if self.context.send_message is self._hook:
            if self._previous is None:
                del self.context.send_message
            else:
                self.context.send_message = self._previous
        await self._merges.close()

    async def _send_message(
        self, session: str | MessageSession, message_chain: MessageChain
    ) -> bool:
        if not self.active or not self.config.get("process_messages", True) or not message_chain.chain:
            return await self._send(session, message_chain)
        try:
            delay = parse_delay_policy(self.config)
            batches = await self._prepare(
                message_chain, self.rules(), self.metadata(proactive_umo=str(session)), session=session,
            )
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
        if not self.active or not self.config.get("process_messages", True) or not result or not result.chain:
            return
        event.set_extra(_EXTRA_PENDING, None)
        batches = await self._prepare(result, self.rules(), self.metadata(event), event=event)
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

    async def _prepare(
        self,
        message: MessageChain,
        doc: dict[str, Any],
        meta: dict[str, Any],
        *,
        event: AstrMessageEvent | None = None,
        session: str | MessageSession | None = None,
    ) -> list[list[Any]]:
        chain = message.chain
        if not any(rule.get("target", "outbound") == "outbound" for rule in doc["rules"]):
            return [chain.copy()]
        batches = [_Batch()]
        if event is not None:
            source = "llm" if event.get_result().is_llm_result() else "reply"
            context = event_context(event, self.context, source)
            send = event.send if context.platform != "webchat" else partial(self._send, context.umo)
        else:
            assert session is not None
            target = MessageSession.from_str(session) if isinstance(session, str) else session
            platform = self.context.get_platform_inst(target.platform_id)
            name = platform.meta().name if platform else ""
            bot_id = ""
            if name == "aiocqhttp":
                # Only a single connected account is unambiguous for proactive sends.
                client = platform.get_client() if hasattr(platform, "get_client") else None
                clients = getattr(client, "_wsr_api_clients", None)
                if isinstance(clients, dict) and len(clients) == 1:
                    bot_id = str(next(iter(clients)))
            elif name == "satori" and getattr(platform, "logins", None):
                bot_id = str((platform.logins[0].get("user") or {}).get("id") or "")
            group = target.message_type == MessageType.GROUP_MESSAGE
            private = target.message_type == MessageType.FRIEND_MESSAGE
            session_id = target.session_id
            group_id = session_id.split("_")[-1] if name == "aiocqhttp" else session_id
            send = partial(self._send, str(target))
            context = MessageContext(
                source="proactive", umo=str(target), session_id=session_id,
                platform_id=target.platform_id, platform=name, self_id=bot_id,
                chat="group" if group else "private" if private else "other",
                group_id=group_id if group else "", user_id=session_id if private else "",
                timezone=str(self.context.get_config(umo=str(target)).get("timezone") or "Asia/Shanghai"),
            )

        context.components = _component_types(chain)

        processing_meta = {**meta, "context": context, "budget": Budget()}

        if "Plain" not in context.components.split(","):
            if not any(
                step["id"] == "merge" and step.get("enabled", True)
                for rule in doc["rules"] for step in rule.get("pipeline", [])
            ):
                return [chain.copy()]
            result = await process_message_async(doc, "", meta=processing_meta)
            if result.segments:
                batches[0].merge = result.segments[0].merge

        for comp in chain:
            if not isinstance(comp, Plain) or not comp.text:
                batches[-1].chain.append(comp)
                continue

            result = await process_message_async(doc, comp.text, meta=processing_meta)
            if result.dropped:
                continue
            for index, segment in enumerate(result.segments):
                if index:
                    batches.append(_Batch())
                if segment.merge:
                    batch = batches[-1]
                    batch.merge = batch.merge.combine(segment.merge) if batch.merge else segment.merge
                if segment.type == "image_base64":
                    batches[-1].chain.append(_image_from_base64(segment.text))
                elif segment.text == comp.text:
                    batches[-1].chain.append(comp)
                elif segment.text:
                    batches[-1].chain.append(Plain(segment.text))

        batches = [batch for batch in batches if _has_content(batch.chain)]
        if not any(batch.merge for batch in batches):
            return [batch.chain for batch in batches]

        # Materialize temporary media before its originating event is cleaned up.
        waiting = []
        immediate = []
        for batch in batches:
            plan = batch.merge
            if not plan:
                immediate.append(batch.chain)
                continue
            if plan.mode == "forward" and context.platform not in {"aiocqhttp", "satori"}:
                plan = replace(plan, mode="newline")
            for index, item in enumerate(batch.chain):
                if isinstance(item, (Image, Record)) and str(item.file).startswith("file://"):
                    try:
                        batch.chain[index] = type(item).fromBase64(await item.convert_to_base64())
                    except Exception:
                        ab_logger.warning("MsgProcessor: could not retain local media, sending immediately")
                        immediate.append(batch.chain)
                        break
            else:
                waiting.append((plan, message.derive(batch.chain)))

        # Commit only after every asynchronous preparation step has finished.
        if not self.active:
            return [batch.chain for batch in batches]
        for plan, prepared in waiting:
            self._merges.add(context.umo, context.self_id, plan, prepared, send)
        return immediate
