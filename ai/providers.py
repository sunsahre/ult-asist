"""Dual-mode AI providers: Local Easy 9B (llama-server) and Cloud Token."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from abc import abstractmethod
from typing import Any

import httpx

import ai.base as ai_base
from ai.local_server import ensure_local_server_running, get_local_model_name
from core.config import AIConfig
from core.events import AlertEvent

logger = logging.getLogger(__name__)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def strip_think_tags(text: str) -> str:
    """Remove optional <think>...</think> reasoning blocks from model output."""
    return _THINK_RE.sub("", text).strip()


def extract_tool_call(text: str) -> tuple[str, dict[str, Any]] | None:
    """Parse a JSON tool call {'tool': ..., 'args': {...}} from raw or fenced text."""
    cleaned = strip_think_tags(text)
    if not cleaned:
        return None
    candidates: list[str] = [cleaned]
    if fence := _FENCE_RE.search(cleaned):
        candidates.insert(0, fence.group(1).strip())
    if (s := cleaned.find("{")) != -1 and (e := cleaned.rfind("}")) > s:
        candidates.append(cleaned[s : e + 1])
    for raw_json in candidates:
        try:
            obj = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(t := obj.get("tool"), str) and t.strip():
            args = obj.get("args")
            return t.strip(), args if isinstance(args, dict) else {}
    return None


def _truncate_json(payload: dict[str, Any], max_chars: int = 1200) -> str:
    """Serialize tool output compactly and bound length for 4096-token contexts."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= max_chars else text[: max_chars - 3] + "..."


async def _post_openai_chat(
    url: str, api_key: str, model: str, messages: list[dict[str, str]], max_tokens: int,
    timeout: float,
) -> str:
    """POST a chat completion request to any OpenAI-compatible endpoint."""
    payload = {"model": model, "messages": messages, "temperature": 0.2, "max_tokens": max_tokens}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers={"Authorization": f"Bearer {api_key}"}, json=payload)
        resp.raise_for_status()
        return str(resp.json()["choices"][0]["message"]["content"])

class _AgenticAIProvider(ai_base.AIProvider):
    """Shared agentic loop, alert triage, and Q&A logic for Local and Cloud providers."""
    def __init__(self, config: AIConfig) -> None:
        self._config = config

    @abstractmethod
    async def _complete(self, messages: list[dict[str, str]], max_tokens: int = 768) -> str:
        """Execute one chat completion request and return assistant text."""

    async def analyze_event(self, event: AlertEvent) -> ai_base.AIAnalysisResult | None:
        """Return a concise 1-2 sentence Turkish triage note for an AlertEvent."""
        if not self.is_enabled:
            return None
        sys_msg = (
            "Sen Windows sistem izleme asistanısın. Uyarıyı 1-2 kısa Türkçe cümle "
            "ile özetle; olası neden ve önerilen adımı yaz."
        )
        usr = f"{event.source} ({event.severity.value}) - {event.title}: {event.message}"
        try:
            msgs = [{"role": "system", "content": sys_msg}, {"role": "user", "content": usr}]
            reply = strip_think_tags(await self._complete(msgs, max_tokens=220))
            return ai_base.AIAnalysisResult(summary=reply) if reply else None
        except Exception as exc:
            logger.warning("AI alert triage skipped (%s): %s", self.name, exc)
            return None

    async def ask(self, prompt: str, context: dict[str, Any] | None = None) -> str:
        """Answer a user question in Turkish with optional telemetry context."""
        sys_msg = "Sen EsliBot, Windows PC yönetim asistanısın. Kısa ve net Türkçe yanıt ver."
        usr = f"Bağlam: {_truncate_json(context)}\n\nSoru: {prompt}" if context else prompt
        try:
            msgs = [{"role": "system", "content": sys_msg}, {"role": "user", "content": usr}]
            return strip_think_tags(await self._complete(msgs, max_tokens=768)) or "Yanıt yok."
        except Exception as exc:
            logger.warning("AI ask failed (%s): %s", self.name, exc)
            return f"⚠️ AI yanıtı alınamadı: {exc}"

    async def run_agent(
        self, prompt: str, system_prompt: str,
        tool_executor: ai_base.ToolCallback | None = None, max_steps: int = 4,
    ) -> ai_base.AgentResponse:
        """Run multi-step tool-calling loop with media and approval collection."""
        msgs = [{"role": "system", "content": system_prompt}, {"role": "user", "content": prompt}]
        tools_used: list[str] = []
        media_actions: list[str] = []
        approvals: list[ai_base.PendingCommandApproval] = []
        def _resp(txt: str) -> ai_base.AgentResponse:
            return ai_base.AgentResponse(
                text=txt, mode=self.mode, model=self.model_label,
                tools_used=tools_used, media_actions=media_actions, pending_approvals=approvals,
            )
        for _ in range(max(1, max_steps)):
            try:
                reply = strip_think_tags(await self._complete(msgs, max_tokens=768))
            except Exception as exc:
                logger.warning("AI agent step failed (%s): %s", self.name, exc)
                return _resp(f"⚠️ AI hatası: {exc}")
            call = extract_tool_call(reply)
            if call is None or tool_executor is None:
                return _resp(reply or "Yanıt üretilemedi.")
            tool_name, args = call
            tools_used.append(tool_name)
            try:
                res = await tool_executor(tool_name, args)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            if isinstance(media := res.get("media_action"), str) and media:
                media_actions.append(media)
            if isinstance(pend := res.get("pending_approval"), ai_base.PendingCommandApproval):
                approvals.append(pend)
            elif isinstance(pend, dict):
                approvals.append(ai_base.PendingCommandApproval(
                    token=str(pend.get("token", "")),
                    shell=str(pend.get("shell", "powershell")),
                    command=str(pend.get("command", "")),
                ))
            msgs.extend([
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"TOOL_RESULT ({tool_name}): {_truncate_json(res)}\n"
                 "Yeterli bilgi varsa JSON kullanmadan kısa Türkçe özet yanıt ver."},
            ])
        try:
            msgs.append({"role": "user", "content": "Araç çağırma; sonuçları Türkçe özetle."})
            final_reply = strip_think_tags(await self._complete(msgs, max_tokens=512))
        except Exception as exc:
            final_reply = f"İşlem tamamlandı ancak özet üretilemedi: {exc}"
        return _resp(final_reply or "İşlem tamamlandı.")


class LocalEasyAIProvider(_AgenticAIProvider):
    """Local 9B llama-server provider with automatic on-demand startup."""
    name = "local_easy"
    mode = "easy"

    def __init__(self, config: AIConfig) -> None:
        super().__init__(config)
        self._detected_model = config.local_model

    @property
    def is_enabled(self) -> bool:
        return self._config.enabled and self._config.mode == "easy"

    @property
    def model_label(self) -> str:
        return self._detected_model

    async def _complete(self, messages: list[dict[str, str]], max_tokens: int = 768) -> str:
        ok, msg = await asyncio.to_thread(ensure_local_server_running, self._config)
        if not ok:
            raise RuntimeError(msg)
        if self._detected_model == "local-model":
            self._detected_model = await asyncio.to_thread(
                get_local_model_name, self._config.local_base_url, self._config.local_api_key
            )
        return await _post_openai_chat(
            f"{self._config.local_base_url.rstrip('/')}/chat/completions",
            self._config.local_api_key, self._config.local_model, messages, max_tokens, 120.0,
        )


class CloudTokenAIProvider(_AgenticAIProvider):
    """Token-authenticated Cloud AI provider (Gemini, OpenAI, OpenRouter, Custom)."""
    name = "cloud_token"
    mode = "cloud"

    @property
    def is_enabled(self) -> bool:
        c = self._config
        return c.enabled and c.mode == "cloud" and bool(c.cloud_api_key)

    @property
    def model_label(self) -> str:
        return f"{self._config.cloud_provider}:{self._config.cloud_model}"

    def _resolve_openai_base_url(self) -> str:
        urls = {"openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1"}
        if base := urls.get(self._config.cloud_provider):
            return base
        if self._config.cloud_base_url:
            return self._config.cloud_base_url.rstrip("/")
        raise ValueError("Custom cloud provider için cloud_base_url gereklidir.")

    async def _complete(self, messages: list[dict[str, str]], max_tokens: int = 768) -> str:
        if not self._config.cloud_api_key:
            raise RuntimeError("Cloud API anahtarı (cloud_api_key) tanımlı değil.")
        if self._config.cloud_provider == "gemini":
            return await self._complete_gemini(messages, max_tokens)
        return await _post_openai_chat(
            f"{self._resolve_openai_base_url()}/chat/completions",
            self._config.cloud_api_key, self._config.cloud_model, messages, max_tokens, 60.0,
        )

    async def _complete_gemini(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        model = self._config.cloud_model or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        sys_parts = [m["content"] for m in messages if m.get("role") == "system" and m["content"]]
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user",
             "parts": [{"text": m["content"]}]}
            for m in messages if m.get("role") != "system"
        ]
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
        }
        if sys_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(sys_parts)}]}
        hdrs = {"x-goog-api-key": self._config.cloud_api_key}
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, headers=hdrs, json=payload)
            resp.raise_for_status()
            parts = resp.json()["candidates"][0]["content"]["parts"]
        return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
