"""Optional live-LLM adapters for mesh agents."""

from __future__ import annotations

import asyncio
import os
from typing import Any, Dict, Iterable

from src.core.token_pass import CREDITS, GATEWAY_URL, only_token_pass, shared_credit_left

from .models import AgentManifest

CREW_MODEL_SETTING = "MESH_TOKEN_PASS_MODEL"
# Vercel puts the server's own identity on each request it hands over, and changes it within the hour.
IDENTITY_HEADER = "x-vercel-oidc-token"

# Module-level shared OpenAI client (avoids per-request construction overhead).
# If the package is absent or the env var is missing at import time we fall back
# to per-request construction inside generate_reply so the module stays importable.
_MESH_CLIENT = None
try:
    from openai import OpenAI as _OpenAI
    from openai import Timeout as _Timeout

    # openai 3.x runs on httpx2 and rejects an old-httpx `httpx.Timeout`.
    _MESH_CLIENT = _OpenAI(
        api_key=os.environ.get("OPENAI_API_KEY", ""),
        timeout=_Timeout(connect=5.0, read=60.0, write=10.0, pool=60.0),
        max_retries=2,
    )
except Exception:
    _MESH_CLIENT = None

try:
    from modules.ai_core.prompt_safety import (
        UNTRUSTED_PREAMBLE,
        sanitize_for_prompt,
        wrap_untrusted,
    )
    _PROMPT_SAFETY_AVAILABLE = True
except ImportError:  # pragma: no cover — graceful degradation
    _PROMPT_SAFETY_AVAILABLE = False


class LiveAdapterUnavailable(RuntimeError):
    """Raised when a live agent adapter cannot produce a reply."""


class OpenAILiveAdapter:
    """Optional OpenAI-backed adapter for live mesh agents."""

    provider = "openai"
    missing = "OPENAI_API_KEY is not configured"
    # A reasoning model's thinking counts against this, so it must leave room for the answer.
    least_output_tokens = 0

    def __init__(self) -> None:
        self.api_key = os.getenv("OPENAI_API_KEY", "")
        self.model = os.getenv("MESH_OPENAI_MODEL", "gpt-6-luna")

    def available(self) -> bool:
        return bool(self.api_key)

    def note_request(self, headers: Any) -> None:
        """Take what this adapter needs from a request to a hosted server: here, nothing."""

    def completed(self) -> str:
        """Describe a finished answer for the message's trace."""
        return "OpenAI live adapter completed successfully"

    def _model_for(self, manifest: AgentManifest) -> str:
        return manifest.model_profile.get("model", self.model)

    def _connect(self) -> Any:
        if _MESH_CLIENT is not None:
            return _MESH_CLIENT
        return self._new_client(api_key=self.api_key, max_retries=2)

    @staticmethod
    def _new_client(**settings: Any) -> Any:
        try:
            from openai import OpenAI, Timeout
        except ImportError as exc:
            raise LiveAdapterUnavailable("openai package is not installed") from exc
        return OpenAI(timeout=Timeout(connect=5.0, read=60.0, write=10.0, pool=60.0), **settings)

    def _routing(self) -> Dict[str, Any]:
        return {}

    async def generate_reply(
        self,
        manifest: AgentManifest,
        user_content: str,
        memory_text: str,
        recent_events: Iterable[dict],
    ) -> str:
        if not self.available():
            raise LiveAdapterUnavailable(self.missing)

        model = self._model_for(manifest)
        max_output_tokens = max(int(manifest.model_profile.get("max_output_tokens", 220)), self.least_output_tokens)
        # Reasoning tokens count against max_output_tokens, so a reasoning model
        # at its default effort can spend these short budgets before it answers.
        effort = manifest.model_profile.get("reasoning_effort")
        reasoning = {"reasoning": {"effort": effort}} if effort else {}

        history_lines = []
        for event in recent_events:
            speaker = event.get("agent_id") or event.get("payload", {}).get("sender_name", "User")
            text = event.get("payload", {}).get("content")
            if text:
                history_lines.append(f"{speaker}: {text}")

        if _PROMPT_SAFETY_AVAILABLE:
            # Scan user_content for injection attempts before embedding
            _ctx_tag = f"live_agent_{manifest.display_name}"
            user_content, _user_findings = sanitize_for_prompt(user_content, context_tag=_ctx_tag)
            if memory_text:
                memory_text, _ = sanitize_for_prompt(memory_text, context_tag=f"{_ctx_tag}_memory")

            _preamble = UNTRUSTED_PREAMBLE + "\n\n"
            _mem_block = (
                wrap_untrusted(memory_text, label="memory")
                if memory_text
                else "No additional memory loaded."
            )
            _history_raw = chr(10).join(history_lines[-8:]) or "No prior channel history."
            _history_block = wrap_untrusted(_history_raw, label="channel_history")
            _user_block = wrap_untrusted(user_content, label="user_input")
        else:
            _preamble = ""
            _mem_block = memory_text or "No additional memory loaded."
            _history_block = chr(10).join(history_lines[-8:]) or "No prior channel history."
            _user_block = user_content

        system_prompt = (
            f"{_preamble}"
            f"You are {manifest.display_name} in the Aurora mesh workspace.\n"
            f"Execution mode: {manifest.execution_mode}.\n"
            f"Respond concisely and operationally.\n"
            "Speak of past work only as your memory or the channel records it. "
            "If neither does, say you have no record.\n"
            f"Memory:\n{_mem_block}"
        )
        user_prompt = (
            f"Recent channel context:\n{_history_block}\n\n"
            f"Incoming message:\n{_user_block}"
        )

        def _request() -> str:
            response = self._connect().responses.create(
                model=model,
                input=[
                    {"role": "system", "content": [{"type": "input_text", "text": system_prompt}]},
                    {"role": "user", "content": [{"type": "input_text", "text": user_prompt}]},
                ],
                max_output_tokens=max_output_tokens,
                **reasoning,
                **self._routing(),
            )
            output_text = getattr(response, "output_text", "")
            if output_text:
                return output_text.strip()
            raise LiveAdapterUnavailable("The model's response did not include output_text")

        try:
            return await asyncio.to_thread(_request)
        except Exception as exc:  # pragma: no cover - network path not used in tests
            raise LiveAdapterUnavailable(str(exc)) from exc


class TokenPassAdapter(OpenAILiveAdapter):
    """Answers for the crew on the team's Vercel Token Pass credit, and stays silent rather than spend anything else.

    One model answers for everyone, because the pass covers only some models. The agents' own model names and any
    OpenAI key are ignored.
    """

    provider = "vercel-token-pass"
    missing = "No Vercel identity has arrived yet"
    least_output_tokens = 1000

    def __init__(self, model: str) -> None:
        """Speak with *model*, one that Token Pass covers."""
        self.model = model
        self.api_key = ""

    def note_request(self, headers: Any) -> None:
        """Keep the server's newest identity, which signs it in to the gateway."""
        self.api_key = headers.get(IDENTITY_HEADER) or self.api_key

    def completed(self) -> str:
        """Name the model, since it is not the one in the agent's file."""
        return f"Answered by {self.model} on Token Pass credit"

    def _model_for(self, manifest: AgentManifest) -> str:
        return self.model

    def _connect(self) -> Any:
        client = self._new_client(api_key=self.api_key, base_url=GATEWAY_URL, max_retries=0)
        balance = client.get(CREDITS, cast_to=object)
        if not shared_credit_left(balance if isinstance(balance, dict) else {}):
            raise LiveAdapterUnavailable("The crew's share of the Token Pass credit is used up for now")
        return client

    def _routing(self) -> Dict[str, Any]:
        return {"extra_body": only_token_pass()}


def open_adapter() -> OpenAILiveAdapter:
    """Choose who speaks for the crew: Token Pass when its model is set, else OpenAI when its key is."""
    model = os.environ.get(CREW_MODEL_SETTING, "").strip()
    return TokenPassAdapter(model) if model else OpenAILiveAdapter()
