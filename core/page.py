"""AstrBot Pages API for rule editing and isolated previews."""

from dataclasses import asdict, fields
from datetime import datetime
from typing import Any, Literal

from astrbot.api import logger
from astrbot.api.star import Context
from astrbot.api.web import error_response, json_response, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .context import MessageContext, selected_rules
from .engine import process_message
from .injection import process_request
from .loader import RuleStore
from .rules import SCHEMA_VERSION, validate_rules


class RulesDocument(BaseModel):
    model_config = ConfigDict(extra="allow")
    schema_version: int = Field(default=SCHEMA_VERSION, le=SCHEMA_VERSION)
    revision: str | None = None
    rules: list[dict[str, Any]]


class ProcessBody(BaseModel):
    message: str = Field(max_length=2_000_000)
    rules: RulesDocument | None = None
    rule_ids: list[str] | None = None
    target: Literal["outbound", "llm_request"] = "outbound"
    system_prompt: str = Field(default="", max_length=2_000_000)
    context: dict[str, str] = Field(default_factory=dict)
    daily_dates: dict[str, str] = Field(default_factory=dict)
    now: datetime | None = None


class PageAPI:
    """Expose the plugin's rule store through authenticated Dashboard routes."""

    def __init__(self, context: Context, store: RuleStore) -> None:
        self.store = store
        self.context = context
        for endpoint, handler, methods, description in (
            ("rules", self.get_rules, ["GET"], "Read message processor rules"),
            ("rules/save", self.save_rules, ["POST"], "Save message processor rules"),
            ("process", self.preview, ["POST"], "Preview message processor rules"),
        ):
            context.register_web_api(
                f"/astrbot_plugin_msgprocessor/{endpoint}", handler, methods, description
            )

    async def get_rules(self):
        """Read editable rules with their file revision."""
        try:
            doc = self.store.read()
            try:
                validate_rules(doc, allow_drafts=True)
            except (TypeError, ValueError) as exc:
                doc["warning"] = str(exc)
            return json_response(doc)
        except (TypeError, ValueError) as exc:
            return error_response(f"无法打开规则文件 · {exc}", status_code=400)
        except OSError:
            logger.exception("MsgProcessor: could not read rules")
            return error_response("无法读取规则文件", status_code=500)

    async def save_rules(self):
        """Validate drafts and replace the current file only if it is unchanged."""
        try:
            body = RulesDocument.model_validate(await request.json(default={}))
            doc = body.model_dump(exclude={"revision", "warning"})
            revision = self.store.save(doc, body.revision)
            return json_response({"saved": self.store.path.name, "revision": revision})
        except ValidationError:
            return error_response("规则文件结构或版本无效", status_code=400)
        except (ValueError, TypeError) as exc:
            return error_response(str(exc), status_code=400)
        except FileExistsError as exc:
            return error_response(str(exc), status_code=409)
        except OSError:
            logger.exception("MsgProcessor: could not save rules")
            return error_response("无法保存规则文件", status_code=500)

    async def preview(self):
        """Preview only the selected stage and rules, without touching live state."""
        try:
            body = ProcessBody.model_validate(await request.json(default={}))
            doc = body.rules.model_dump() if body.rules is not None else self.store.read()
            doc["rules"] = selected_rules(doc, body.target, body.rule_ids)
            validate_rules(doc)
            params = {f.name: body.context[f.name] for f in fields(MessageContext) if f.name in body.context}
            if not params.get("timezone"):
                params["timezone"] = str(
                    self.context.get_config(umo=params.get("umo") or None).get("timezone")
                    or "Asia/Shanghai"
                )
            context = MessageContext(**params)
            if body.target == "llm_request":
                context.source = "request"
                result = process_request(
                    doc, body.message, body.system_prompt, context, trace=True,
                    daily_dates=body.daily_dates, rule_ids=body.rule_ids, now=body.now,
                )
                return json_response({
                    "schema_version": 1,
                    "input": body.message,
                    "segments": [{"type": "plain", "text": result.prompt}],
                    "effects": [asdict(effect) for effect in result.effects],
                    "dropped": False,
                    "unchanged": not result.blocks,
                    "output": result.prompt,
                    "request": {
                        "prompt": result.prompt,
                        "system_prompt": result.system_prompt,
                        "parts": result.parts,
                        "blocks": result.blocks,
                        "daily_dates": result.daily_dates,
                    },
                })
            context.source = context.source or "llm"
            result = process_message(
                doc, body.message, rule_ids=body.rule_ids, meta={"context": context, "now": body.now}
            )
            return json_response(result.to_api_dict())
        except ValidationError:
            return error_response("请检查预览内容、规则和时间格式", status_code=400)
        except (ValueError, TypeError, KeyError) as exc:
            return error_response(str(exc), status_code=400)
        except Exception:
            logger.exception("MsgProcessor: preview failed")
            return error_response("规则预览失败，请检查规则配置和插件日志", status_code=500)
