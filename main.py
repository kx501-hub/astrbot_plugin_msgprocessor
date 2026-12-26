"""AstrBot entry point for request injection, outgoing messages and Pages."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

from astrbot.api import logger as ab_logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, StarTools
from astrbot.core.agent.message import TextPart
from astrbot.core.exceptions import EmptyModelOutputError

from .core.config import build_config
from .core.injection import InjectionContext, process_request
from .core.loader import load_rules_from_path
from .core.modules import review_llm_fallback, translate_llm_fallback
from .core.prompts import render_llm_prompt, resolve_step_prompt
from .core.page import PageAPI
from .delivery import Delivery

_ROOT = Path(__file__).resolve().parent
_SAMPLE_RULES = _ROOT / "sample_rules.json"


def _llm_provider(cfg: dict[str, Any], key: str) -> tuple[bool, str | None]:
    raw = cfg.get(key, "default")
    s = "" if raw is None else str(raw).strip()
    if not s:
        return False, None
    if s.lower() == "default":
        return True, None
    return True, s


_DEFAULT_TRANSLATE_PROMPT = "请将以下文本翻译成中文，只输出译文，不要解释。"
_DEFAULT_REVIEW_PROMPT = (
    "以下是即将发到聊天平台的回复。若含连续空行：\n"
    "- 若是文章/长文排版，保持原样\n"
    "- 若是日常闲聊且应分多条发送，用单独一行的 --- 分隔各段，去掉多余空行\n"
    "只输出修正后正文。\n\n{{text}}"
)


class MsgProcessorStar(Star):
    def __init__(self, context: Context, config: Any = None) -> None:
        super().__init__(context)
        self._data_dir = Path(StarTools.get_data_dir(None))
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._rules_path = self._data_dir / "rules.json"
        self._injection_lock = asyncio.Lock()
        self._init_rules()
        self._cfg = build_config(
            self._data_dir,
            config,
            on_error=lambda _e: ab_logger.exception("MsgProcessor: 读取 config.json 失败"),
        )
        self._rules_mtime: float | None = None
        self._rules_cache: dict[str, Any] | None = None
        self._page_api = PageAPI(context, self._rules_path)
        self._delivery = Delivery(context, self._cfg, self._rules_doc, self._llm_meta)

    def _init_rules(self) -> None:
        if self._rules_path.is_file():
            return
        if _SAMPLE_RULES.is_file():
            shutil.copy2(_SAMPLE_RULES, self._rules_path)
            ab_logger.info("MsgProcessor: 已从 sample_rules.json 初始化 %s", self._rules_path)
        else:
            stub = {"schema_version": 5, "rules": []}
            with open(self._rules_path, "w", encoding="utf-8") as f:
                json.dump(stub, f, ensure_ascii=False, indent=2)

    def _rules_doc(self) -> dict[str, Any]:
        if not self._rules_path.is_file():
            return {"schema_version": 5, "rules": []}
        try:
            mtime = self._rules_path.stat().st_mtime
        except OSError:
            return {"schema_version": 5, "rules": []}
        if self._rules_cache is not None and self._rules_mtime == mtime:
            return self._rules_cache
        try:
            doc = load_rules_from_path(self._rules_path)
        except Exception:
            ab_logger.exception("MsgProcessor: 加载 rules.json 失败")
            return {"schema_version": 5, "rules": []}
        self._rules_mtime = mtime
        self._rules_cache = doc
        return doc

    async def terminate(self) -> None:
        self.context.registered_web_apis[:] = [
            api for api in self.context.registered_web_apis
            if getattr(api[1], "__self__", None) is not self._page_api
        ]
        ab_logger.info("MsgProcessor stopped")
        self._delivery.close()

    async def _llm_generate_text(
        self,
        *,
        event: AstrMessageEvent | None,
        proactive_umo: str | None,
        provider_key: str,
        prompt: str,
    ) -> str | None:
        use_llm, fixed_provider = _llm_provider(self._cfg, provider_key)
        if not use_llm:
            return None
        ctx = self.context
        try:
            if fixed_provider is None:
                if proactive_umo is not None:
                    umo = proactive_umo
                elif event is not None:
                    umo = event.unified_msg_origin
                else:
                    return None
                pid = await ctx.get_current_chat_provider_id(umo=umo)
            else:
                pid = fixed_provider
            resp = await ctx.llm_generate(chat_provider_id=pid, prompt=prompt)
            out = (getattr(resp, "completion_text", None) or "").strip()
            return out or None
        except EmptyModelOutputError as e:
            ab_logger.warning(
                "MsgProcessor: LLM 空输出，回退原文 (%s): %s",
                provider_key,
                e,
            )
            return None
        except Exception:
            ab_logger.exception("MsgProcessor: LLM 调用失败 (%s)", provider_key)
            return None

    def _llm_meta(
        self,
        event: AstrMessageEvent | None = None,
        *,
        proactive_umo: str | None = None,
    ) -> dict[str, Any]:
        cfg = self._cfg
        star = self

        async def translate(text: str, scfg: dict[str, Any], _pctx: Any, _hit: Any) -> str:
            instruction = resolve_step_prompt(
                scfg,
                str(cfg.get("llm_translate_prompt") or ""),
                default=_DEFAULT_TRANSLATE_PROMPT,
            )
            prompt = render_llm_prompt(instruction, text)
            out = await star._llm_generate_text(
                event=event,
                proactive_umo=proactive_umo,
                provider_key="translate_llm",
                prompt=prompt,
            )
            return out if out else translate_llm_fallback(text, scfg)

        async def review(text: str, scfg: dict[str, Any], _pctx: Any, _hit: Any) -> str:
            instruction = resolve_step_prompt(
                scfg,
                str(cfg.get("llm_review_prompt") or ""),
                default=_DEFAULT_REVIEW_PROMPT,
            )
            prompt = render_llm_prompt(instruction, text)
            out = await star._llm_generate_text(
                event=event,
                proactive_umo=proactive_umo,
                provider_key="review_llm",
                prompt=prompt,
            )
            return out if out else review_llm_fallback(text, scfg)

        return {"translate_llm": translate, "review_llm": review}

    @filter.on_llm_request()
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Apply LLM request rules and persist successful daily injections.

        Args:
            event: Incoming chat event supplying sender metadata.
            req: Mutable request about to be sent to the provider.
        """
        try:
            doc = self._rules_doc()
            if not any(r.get("target") == "llm_request" and r.get("enabled", True) for r in doc.get("rules", []) if isinstance(r, dict)):
                return
            sender = event.message_obj.sender
            session_key = json.dumps([
                str(event.unified_msg_origin),
                str(getattr(req.conversation, "cid", "") or req.session_id or ""),
            ])
            ctx = InjectionContext(
                user_id=str(event.get_sender_id()),
                user_nickname=str(getattr(sender, "nickname", "") or event.get_sender_id()),
                group_id=str(event.get_group_id() or ""),
                umo=str(event.unified_msg_origin),
                session_id=str(req.session_id or event.unified_msg_origin),
                conversation_id=str(getattr(req.conversation, "cid", "") or ""),
                self_id=str(event.get_self_id()),
                timezone=str(self.context.get_config(umo=event.unified_msg_origin).get("timezone") or "Asia/Shanghai"),
            )
            async with self._injection_lock:
                dates = await self.get_kv_data("injection_daily_dates", {})
                result = process_request(
                    doc, req.prompt or "", req.system_prompt or "", ctx,
                    daily_dates=dates if isinstance(dates, dict) else {},
                )
                if not result.blocks:
                    return
                parts = []
                for part in result.parts:
                    content = TextPart(text=part["text"])
                    if part["ephemeral"]:
                        content.mark_as_temp()
                    parts.append(content)
                req.prompt = result.prompt
                req.system_prompt = result.system_prompt
                req.extra_user_content_parts.extend(parts)
                if result.daily_dates != dates:
                    await self.put_kv_data("injection_daily_dates", result.daily_dates)
            reports = event.get_extra("_msgdebugger_events", [])
            if isinstance(reports, list) and len(reports) < 100:
                rule_ids = list(dict.fromkeys(block["rule_id"] for block in result.blocks))
                report = {
                    "version": 1,
                    "source": "astrbot_plugin_msgprocessor",
                    "kind": "prompt_injection",
                    "summary": f"已应用 {len(rule_ids)} 条请求规则，共 {len(result.blocks)} 项改动",
                    "data": {
                        "date": result.date,
                        "session_key": session_key,
                        "rule_ids": rule_ids,
                        "blocks": result.blocks,
                    },
                }
                event.set_extra("_msgdebugger_events", [*reports, report])
        except Exception:
            ab_logger.exception("MsgProcessor: LLM request processing failed")

    @filter.on_decorating_result()
    async def on_decorating_result(self, event: AstrMessageEvent) -> None:
        """Apply rules to an outgoing reply before AstrBot sends it."""
        try:
            await self._delivery.decorate(event)
        except Exception:
            ab_logger.exception("MsgProcessor: could not prepare reply")

    @filter.after_message_sent()
    async def on_after_sent(self, event: AstrMessageEvent) -> None:
        """Send subsequent parts of a split reply in order."""
        try:
            await self._delivery.after_sent(event)
        except Exception:
            ab_logger.exception("MsgProcessor: follow-up delivery failed")
