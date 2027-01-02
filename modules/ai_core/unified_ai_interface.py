"""
Unified AI Interface for Aurora CloudBank Symbolic

Multi-model AI abstraction layer supporting:
- Claude Opus 5, Claude Sonnet 5
- GPT-6.1 Sol and GPT-6 Astra through the Responses API
- Intelligent fallback chains
- Runtime model selection
- Performance tracking and optimization
"""

import asyncio
import copy
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from prometheus_client import Counter

logger = logging.getLogger(__name__)

MODEL_PROVIDER_NOT_FOUND_TOTAL = Counter(
    "aurora_ai_model_provider_not_found_total",
    "Provider model-not-found responses observed before AI fallback",
    ("provider", "model"),
)


class AIProvider(Enum):
    """Supported AI providers"""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class AIModel(Enum):
    """Supported AI models with version tracking.

    Catalog reconciliation: 2027-01-02 (published provider documentation).
    Sources and lifecycle notes: docs/MODEL_CATALOG_VERIFICATION_2027-01-02.md.

    Identifiers tagged "UNVERIFIED placeholder" below are aspirational and are
    NOT confirmed against the provider's live catalog. They are gated by
    ``available=False`` and ``enabled=False`` in ``CAPABILITIES`` so they can
    never be selected through the public interface (see
    ``select_optimal_model``). Promote one to a live identifier only after
    confirming it against the provider catalog and recording a dated source;
    routing policy can then enable it independently.

    A "Published catalog" tag means the identifier was checked against the
    provider's documentation; it does not establish account-specific API access.
    The previous Claude entries violated that rule: a
    retired identifier (``claude-3-5-sonnet-20241022``, retired 2025-10-28)
    carried the tag while being the only selectable Anthropic model, and the
    gated entry (``claude-4-5-opus-20250115``) named a release that never
    existed in any form. Both were replaced against the current Anthropic
    catalog. Anthropic IDs below take no date suffix — they are complete as
    written.
    """

    # Claude family — published catalog checked on 2027-01-02
    CLAUDE_OPUS_5_6 = "claude-opus-5-6"  # Current Opus; comparison candidate (enabled=False)
    CLAUDE_SONNET_5_6 = "claude-sonnet-5-6"  # Current Sonnet; comparison candidate (enabled=False)
    CLAUDE_OPUS_5 = "claude-opus-5"  # Published catalog: active legacy model
    CLAUDE_SONNET_5 = "claude-sonnet-5"  # Published catalog: active legacy model

    # GPT family — direct OpenAI models
    GPT_6_3_ASTRA = "gpt-6.3-astra"  # Current Astra; comparison candidate (enabled=False)
    GPT_6_2_SOL = "gpt-6.2-sol"  # Current Sol; comparison candidate (enabled=False)
    GPT_6_1_SOL = "gpt-6.1-sol"  # Published catalog: 2026-12-20
    GPT_6_ASTRA = "gpt-6-astra"  # Published catalog: 2026-12-19
    GPT_4 = "gpt-4"  # Shut down 2026-10-23; available=False
    GPT_4_TURBO = "gpt-4-turbo-preview"  # Defined but no capability profile -> not selectable
    GPT_4O = "gpt-4o"  # Legacy identifier; disabled after migration
    GPT_5 = "gpt-5"  # UNVERIFIED placeholder (available=False)
    GPT_5_CODEX = "gpt-5-codex"  # UNVERIFIED placeholder (available=False)


# OpenAI models that take a reasoning effort, and the effort sent when the caller names none.
OPENAI_REASONING_MODELS = frozenset(
    {AIModel.GPT_6_1_SOL, AIModel.GPT_6_ASTRA, AIModel.GPT_6_2_SOL, AIModel.GPT_6_3_ASTRA}
)
OPENAI_DEFAULT_EFFORT = "medium"
REASONING_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
# Chosen only when a caller names them, never as a last resort.
OPT_IN_MODELS = frozenset({AIModel.GPT_6_ASTRA, AIModel.GPT_6_3_ASTRA})


@dataclass
class ModelCapabilities:
    """Capabilities profile for each AI model"""

    model: AIModel
    provider: AIProvider
    context_window: int
    max_output_tokens: int
    supports_function_calling: bool = True
    supports_vision: bool = False
    supports_code_execution: bool = False
    reasoning_strength: int = 5  # 1-10 scale
    code_generation_strength: int = 5  # 1-10 scale
    mathematical_strength: int = 5  # 1-10 scale
    cost_per_1k_tokens: float = 0.0  # USD
    latency_avg_ms: int = 1000
    # Provider/catalog fact: this identifier exists and has a dated source.
    available: bool = True
    # Local routing policy: operators may disable a verified model without
    # erasing the catalog fact that it exists.
    enabled: bool = True

    # Machine-readable verification claim, replacing the "# Verified live"
    # comment convention. A comment is a *claim*; nothing can falsify it, which
    # is how a model retired on 2025-10-28 kept its "Verified live" tag while
    # being the only selectable Anthropic entry (#1329).
    #
    # verified_on: ISO date (YYYY-MM-DD) the entry was last checked against the
    #     source named below. Empty means never verified.
    # verified_source: where the check was made --
    #     "models-api"   the provider's own Models endpoint (authoritative)
    #     "pricing-docs" published pricing pages; the Models API exposes no cost
    #     "manual"       a human read the catalog; weakest, still dated
    #     "unverified"   deliberately unchecked; must not be selectable
    #
    # tests/test_model_catalog_freshness.py fails the build when a selectable
    # entry's claim ages past the threshold, which puts a clock on the pricing
    # numbers no API can confirm.
    verified_on: str = ""
    verified_source: str = "unverified"

    @property
    def routable(self) -> bool:
        """Whether live selection may route traffic to this model."""
        return self.available and self.enabled


@dataclass
class AIRequest:
    """Unified request structure for AI interactions"""

    prompt: str
    system_prompt: Optional[str] = None
    max_tokens: int = 4096
    temperature: float = 0.7
    top_p: float = 0.9
    model_preference: Optional[AIModel] = None
    fallback_chain: List[AIModel] = field(default_factory=list)
    functions: Optional[List[Dict[str, Any]]] = None
    context_tag: str = "aurora_ai_request"
    dlp_tracking: bool = True
    safety_level: str = "high"
    stream: bool = False
    user_id: str = "anonymous"
    # None keeps each provider path's default: medium for GPT, the model's own for Claude.
    reasoning_effort: Optional[str] = None


@dataclass
class AIResponse:
    """Unified response structure from AI models"""

    content: str
    model_used: AIModel
    provider: AIProvider
    tokens_used: int
    latency_ms: float
    success: bool = True
    error: Optional[str] = None
    function_calls: Optional[List[Dict[str, Any]]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    context_tag: str = "aurora_ai_response"
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def _anthropic_tool(func: Dict[str, Any]) -> Dict[str, Any]:
    """Return a flat function definition in the shape the Anthropic Messages API expects."""
    schema = func.get("parameters") or {"type": "object", "properties": {}}
    return {"name": func["name"], "description": func.get("description", ""), "input_schema": schema}


def _anthropic_calls(blocks: List[Any]) -> List[Dict[str, Any]]:
    """Return tool_use blocks in the same function-call shape the OpenAI path returns."""
    return [
        {"id": b.id, "type": "function", "function": {"name": b.name, "arguments": json.dumps(b.input)}}
        for b in blocks
        if b.type == "tool_use"
    ]


def _check_effort(effort: str) -> str:
    """Return a supported reasoning effort, or refuse it before a request is billed."""
    if effort not in REASONING_EFFORTS:
        raise ValueError("Unsupported reasoning effort")
    return effort


class UnifiedAIInterface:
    """
    Unified interface for multi-model AI interactions

    Features:
    - Automatic model selection based on task requirements
    - Intelligent fallback chains for reliability
    - Performance tracking and optimization
    - Cost management and budgeting
    - DLP-compliant request/response tracking
    """

    # Model capabilities registry. cost_per_1k_tokens is the standard uncached
    # input-token price; output/tool costs and latency/strength estimates are
    # not verified by these published-catalog claims. See the source receipt.
    CAPABILITIES: Dict[AIModel, ModelCapabilities] = {
        AIModel.CLAUDE_OPUS_5: ModelCapabilities(
            model=AIModel.CLAUDE_OPUS_5,
            provider=AIProvider.ANTHROPIC,
            context_window=1_000_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.005,  # $5 / 1M input tokens
            latency_avg_ms=1200,
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.CLAUDE_SONNET_5: ModelCapabilities(
            model=AIModel.CLAUDE_SONNET_5,
            provider=AIProvider.ANTHROPIC,
            context_window=1_000_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=9,
            code_generation_strength=9,
            mathematical_strength=9,
            cost_per_1k_tokens=0.002,  # $2 / 1M input tokens
            latency_avg_ms=800,
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_6_1_SOL: ModelCapabilities(
            model=AIModel.GPT_6_1_SOL,
            provider=AIProvider.OPENAI,
            context_window=1_050_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.002,  # Standard uncached input; long-context surcharges apply.
            verified_on="2026-12-20",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_6_ASTRA: ModelCapabilities(
            model=AIModel.GPT_6_ASTRA,
            provider=AIProvider.OPENAI,
            context_window=1_050_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.01,  # Standard uncached input; long-context surcharges apply.
            verified_on="2026-12-19",
            verified_source="pricing-docs",
        ),
        AIModel.CLAUDE_OPUS_5_6: ModelCapabilities(
            model=AIModel.CLAUDE_OPUS_5_6,
            provider=AIProvider.ANTHROPIC,
            context_window=1_000_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.004,  # $4 / 1M input tokens
            enabled=False,  # Comparison candidate; routing waits for the T1 result.
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.CLAUDE_SONNET_5_6: ModelCapabilities(
            model=AIModel.CLAUDE_SONNET_5_6,
            provider=AIProvider.ANTHROPIC,
            context_window=1_000_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=9,
            code_generation_strength=9,
            mathematical_strength=9,
            cost_per_1k_tokens=0.002,  # $2 / 1M input tokens
            enabled=False,  # Comparison candidate; routing waits for the T1 result.
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_6_2_SOL: ModelCapabilities(
            model=AIModel.GPT_6_2_SOL,
            provider=AIProvider.OPENAI,
            context_window=1_050_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.002,  # Standard uncached input; long-context surcharges apply.
            enabled=False,  # Comparison candidate; routing waits for the T1 result.
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_6_3_ASTRA: ModelCapabilities(
            model=AIModel.GPT_6_3_ASTRA,
            provider=AIProvider.OPENAI,
            context_window=1_050_000,
            max_output_tokens=128_000,
            supports_function_calling=True,
            supports_vision=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.008,  # Standard uncached input; long-context surcharges apply.
            enabled=False,  # Comparison candidate; routing waits for the T1 result.
            verified_on="2027-01-02",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_4: ModelCapabilities(
            model=AIModel.GPT_4,
            provider=AIProvider.OPENAI,
            context_window=8192,
            max_output_tokens=8192,
            supports_function_calling=True,
            reasoning_strength=8,
            code_generation_strength=7,
            mathematical_strength=8,
            cost_per_1k_tokens=0.03,
            latency_avg_ms=1500,
            available=False,  # Provider shut down gpt-4 on 2026-10-23.
            enabled=False,
            verified_on="2026-11-07",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_4O: ModelCapabilities(
            model=AIModel.GPT_4O,
            provider=AIProvider.OPENAI,
            context_window=128_000,
            max_output_tokens=16_384,
            supports_function_calling=True,
            supports_vision=True,
            reasoning_strength=9,
            code_generation_strength=8,
            mathematical_strength=8,
            cost_per_1k_tokens=0.0025,  # Historical $2.50 / 1M input tokens
            latency_avg_ms=600,
            available=False,  # Migrated to GPT-6.1 Sol before retirement.
            enabled=False,
            verified_on="2026-11-07",
            verified_source="pricing-docs",
        ),
        AIModel.GPT_5: ModelCapabilities(
            model=AIModel.GPT_5,
            provider=AIProvider.OPENAI,
            context_window=1_000_000,  # Expected
            max_output_tokens=32768,  # Expected
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=10,
            code_generation_strength=10,
            mathematical_strength=10,
            cost_per_1k_tokens=0.02,  # Expected pricing
            latency_avg_ms=1000,
            available=False,  # Not yet released
            enabled=False,
            verified_on="",
            verified_source="unverified",
        ),
        AIModel.GPT_5_CODEX: ModelCapabilities(
            model=AIModel.GPT_5_CODEX,
            provider=AIProvider.OPENAI,
            context_window=1_000_000,  # Expected
            max_output_tokens=32768,  # Expected
            supports_function_calling=True,
            supports_vision=True,
            supports_code_execution=True,
            reasoning_strength=9,
            code_generation_strength=10,
            mathematical_strength=9,
            cost_per_1k_tokens=0.025,  # Expected pricing
            latency_avg_ms=900,
            available=False,  # Not yet released
            enabled=False,
            verified_on="",
            verified_source="unverified",
        ),
    }

    # Default fallback chains for different task types
    FALLBACK_CHAINS = {
        "reasoning": [AIModel.CLAUDE_OPUS_5, AIModel.GPT_6_1_SOL, AIModel.CLAUDE_SONNET_5],
        "code_generation": [AIModel.GPT_6_1_SOL, AIModel.CLAUDE_OPUS_5, AIModel.CLAUDE_SONNET_5],
        "mathematical": [AIModel.CLAUDE_OPUS_5, AIModel.CLAUDE_SONNET_5, AIModel.GPT_6_1_SOL],
        "general": [AIModel.GPT_6_1_SOL, AIModel.CLAUDE_SONNET_5, AIModel.CLAUDE_OPUS_5],
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize unified AI interface"""
        self.config = config or {}

        # Per-instance capability table.
        #
        # CAPABILITIES is declared at class level, so every instance shared one
        # dict and enable_model()/disable_model() mutated it process-wide: one
        # caller changing routing policy changed it for every other caller,
        # including the IDs deliberately shipped as unavailable, unverified
        # placeholders. A gate that any instance can silently open for all the
        # others is not a gate.
        #
        # deepcopy because the values are mutable ModelCapabilities dataclasses;
        # a shallow copy would still share them.
        self.CAPABILITIES = copy.deepcopy(type(self).CAPABILITIES)

        self.anthropic_client = None
        self.openai_client = None
        self.performance_metrics: Dict[AIModel, List[float]] = {}
        self.usage_stats: Dict[AIModel, Dict[str, int]] = {}
        _concurrency_limit = int(os.environ.get("AI_CONCURRENCY_LIMIT", "16"))
        self._semaphore = asyncio.Semaphore(_concurrency_limit)

        # Token budget enforcement — import lazily so the rest of the interface
        # works even if the budget module has import problems.
        try:
            from modules.ai_core.token_budget import token_budget as _budget
            self._budget = _budget
        except Exception as _budget_err:  # pragma: no cover
            logger.warning(
                "TokenBudget initialization failed, continuing without budget enforcement: %s",
                _budget_err,
            )
            self._budget = None

        self._initialize_clients()

    def _initialize_clients(self):
        """Initialize AI provider clients with graceful degradation"""
        # Try Anthropic
        try:
            import anthropic

            # Use the SDK's own re-export rather than constructing an
            # `httpx.Timeout`. anthropic 1.x moved its HTTP layer to httpx2, and
            # an old-httpx Timeout handed to that client fails every request
            # with a misleading `APIConnectionError: Connection error.` rather
            # than a type error. `anthropic.Timeout` is correct on both the
            # currently pinned 0.120.2 and on 1.x. See #1560.
            _TIMEOUT = anthropic.Timeout(connect=5.0, read=60.0, write=10.0, pool=60.0)
            _MAX_RETRIES = 2

            self.anthropic_client = anthropic.AsyncAnthropic(
                api_key=self.config.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", ""),
                timeout=_TIMEOUT,
                max_retries=_MAX_RETRIES,
            )
            logger.info("✅ Anthropic client initialized")
        except ImportError:
            logger.warning("⚠️  Anthropic library not available - install: pip install anthropic>=0.40.0")
        except Exception as e:
            logger.warning(f"⚠️  Anthropic client initialization failed: {e}")

        # Try OpenAI
        try:
            import openai

            # Same trap as the Anthropic client above: openai 3.x builds its client
            # on httpx2 and rejects an old-httpx `httpx.Timeout` with a TypeError,
            # which the broad except below turned into a silent "client not
            # initialized". `openai.Timeout` is the SDK's own re-export.
            _TIMEOUT = openai.Timeout(connect=5.0, read=60.0, write=10.0, pool=60.0)
            _MAX_RETRIES = 2

            self.openai_client = openai.AsyncOpenAI(
                api_key=self.config.get("openai_api_key") or os.environ.get("OPENAI_API_KEY"),
                timeout=_TIMEOUT,
                max_retries=_MAX_RETRIES,
            )
            logger.info("✅ OpenAI client initialized")
        except ImportError:
            logger.warning("⚠️  OpenAI library not available - install: pip install openai>=1.50.0")
        except Exception as e:
            logger.warning(f"⚠️  OpenAI client initialization failed: {e}")

        # Surface routing state separately from provider/catalog existence.
        active = [model.value for model, caps in self.CAPABILITIES.items() if caps.routable]
        gated = [model.value for model, caps in self.CAPABILITIES.items() if not caps.routable]
        logger.info("🧭 Routable AI models (available and enabled): %s", ", ".join(active) or "none")
        if gated:
            logger.info("🚧 Gated AI models (unavailable or disabled): %s", ", ".join(gated))

    async def select_optimal_model(
        self, request: AIRequest, task_type: str = "general"
    ) -> AIModel:
        """
        Select optimal model based on request requirements and task type

        Args:
            request: AI request with preferences
            task_type: Type of task (reasoning, code_generation, mathematical, general)

        Returns:
            Selected AI model
        """
        # Use explicit preference if provided and routable
        if request.model_preference:
            caps = self.CAPABILITIES.get(request.model_preference)
            if caps and caps.routable:
                return request.model_preference

        # Use fallback chain if provided
        if request.fallback_chain:
            for model in request.fallback_chain:
                caps = self.CAPABILITIES.get(model)
                if caps and caps.routable:
                    return model

        # Use task-specific fallback chain
        fallback = self.FALLBACK_CHAINS.get(task_type, self.FALLBACK_CHAINS["general"])
        for model in fallback:
            caps = self.CAPABILITIES.get(model)
            if caps and caps.routable:
                return model

        # Astra is opt-in, including when all ordinary defaults are disabled.
        for model, caps in self.CAPABILITIES.items():
            if caps.routable and model not in OPT_IN_MODELS:
                return model

        raise RuntimeError("No AI models available and enabled")

    @staticmethod
    def _is_model_not_found(error: Exception) -> bool:
        """Recognize provider model-not-found failures across SDK shapes."""
        status_code = getattr(error, "status_code", None)
        if status_code is None:
            status_code = getattr(getattr(error, "response", None), "status_code", None)
        if status_code is not None:
            return status_code == 404
        detail = str(error).lower()
        return any(
            marker in detail
            for marker in ("model_not_found", "model not found", "not_found_error")
        )

    @classmethod
    def _alert_on_model_not_found(
        cls,
        model: AIModel,
        caps: ModelCapabilities,
        error: Exception,
    ) -> None:
        """Emit an operator-visible metric and log before attempting fallback."""
        if not cls._is_model_not_found(error):
            return
        MODEL_PROVIDER_NOT_FOUND_TOTAL.labels(
            provider=caps.provider.value,
            model=model.value,
        ).inc()
        logger.critical(
            "MODEL CATALOG ALERT: provider returned 404/not-found for enabled "
            "model %s (%s); attempting fallback",
            model.value,
            caps.provider.value,
        )

    async def execute_request(
        self, request: AIRequest, task_type: str = "general"
    ) -> AIResponse:
        """
        Execute AI request with automatic model selection and fallback

        Args:
            request: AI request specification
            task_type: Type of task for optimal model selection

        Returns:
            AI response with metadata

        Raises:
            TokenBudgetExceededError: When a token cap is breached.
        """
        from modules.ai_core.token_budget import TokenBudgetExceededError

        model = await self.select_optimal_model(request, task_type)
        caps = self.CAPABILITIES[model]

        # Pre-call budget check (uses request.max_tokens as conservative estimate)
        if self._budget is not None:
            self._budget.check_pre_call(
                user_id=request.user_id,
                max_tokens_requested=request.max_tokens,
                context_tag=request.context_tag,
            )

        try:
            if caps.provider == AIProvider.ANTHROPIC:
                response = await self._execute_anthropic(request, model)
            elif caps.provider == AIProvider.OPENAI:
                response = await self._execute_openai(request, model)
            else:
                raise ValueError(f"Unknown provider: {caps.provider}")

            return self._finalize_response(request, response)

        except TokenBudgetExceededError:
            # Budget errors indicate limits are reached, not transient failures.
            # Retrying fallback models would fail again and waste billed tokens.
            raise

        except Exception as e:
            logger.error(f"Model {model.value} failed: {e}")
            self._alert_on_model_not_found(model, caps, e)

            # Try fallback chain
            fallback = request.fallback_chain or self.FALLBACK_CHAINS.get(
                task_type, self.FALLBACK_CHAINS["general"]
            )

            for attempt, fallback_model in enumerate(fallback):
                if fallback_model == model:
                    continue  # Skip the failed model

                fallback_caps = self.CAPABILITIES.get(fallback_model)
                if not fallback_caps or not fallback_caps.routable:
                    continue

                if attempt > 0:
                    await asyncio.sleep(0.5 * (2 ** (attempt - 1)))

                try:
                    if self._budget is not None:
                        self._budget.check_pre_call(
                            user_id=request.user_id,
                            max_tokens_requested=request.max_tokens,
                            context_tag=request.context_tag,
                        )
                    logger.info(f"Trying fallback model: {fallback_model.value}")
                    if fallback_caps.provider == AIProvider.ANTHROPIC:
                        response = await self._execute_anthropic(request, fallback_model)
                    elif fallback_caps.provider == AIProvider.OPENAI:
                        response = await self._execute_openai(request, fallback_model)
                    else:
                        continue

                    return self._finalize_response(request, response)

                except TokenBudgetExceededError:
                    raise

                except Exception as fallback_error:
                    logger.error(f"Fallback model {fallback_model.value} failed: {fallback_error}")
                    self._alert_on_model_not_found(
                        fallback_model,
                        fallback_caps,
                        fallback_error,
                    )
                    continue

            # All models failed
            return AIResponse(
                content="",
                model_used=model,
                provider=caps.provider,
                tokens_used=0,
                latency_ms=0,
                success=False,
                error=f"All models failed. Last error: {str(e)}",
                context_tag=request.context_tag,
            )

    def _finalize_response(self, request: AIRequest, response: AIResponse) -> AIResponse:
        """Account for billed output before returning or entering provider fallback."""
        if self._budget is not None and response.tokens_used > 0:
            self._budget.record_usage(
                user_id=request.user_id,
                tokens_used=response.tokens_used,
                context_tag=request.context_tag,
            )
        # A failed Responses result is a provider failure, even on HTTP 200.
        # Incomplete output remains visible to callers without a billed retry.
        if not response.success and response.metadata.get("finish_reason") == "failed":
            raise RuntimeError(response.error or "OpenAI response failed")
        return response

    async def _execute_anthropic(self, request: AIRequest, model: AIModel) -> AIResponse:
        """Execute request using Anthropic API"""
        if not self.anthropic_client:
            raise RuntimeError("Anthropic client not initialized")

        start_time = asyncio.get_event_loop().time()

        messages = [{"role": "user", "content": request.prompt}]

        # `temperature` / `top_p` / `top_k` are deliberately not sent.
        # Sampling parameters were removed from the Claude models this
        # interface can select: Opus 5, Sonnet 5 and their 5.6 versions reject a
        # request that carries any of them. They are also absent from the
        # anthropic 1.x `messages.create()` signature, so passing them raises
        # TypeError there before a request is even made. `AIRequest.temperature`
        # and `.top_p` remain compatibility fields; reasoning OpenAI models
        # also omit them.
        extra: Dict[str, Any] = {}
        if request.functions:
            extra["tools"] = [_anthropic_tool(func) for func in request.functions]
        if request.reasoning_effort is not None:
            extra["output_config"] = {"effort": _check_effort(request.reasoning_effort)}
        response = await self.anthropic_client.messages.create(
            model=model.value,
            max_tokens=request.max_tokens,
            system=request.system_prompt or "",
            messages=messages,
            **extra,
        )

        latency = (asyncio.get_event_loop().time() - start_time) * 1000

        return AIResponse(
            content="".join(block.text for block in response.content if block.type == "text"),
            model_used=model,
            provider=AIProvider.ANTHROPIC,
            tokens_used=response.usage.input_tokens + response.usage.output_tokens,
            latency_ms=latency,
            # A safety refusal arrives as HTTP 200, so it must not read as an answer.
            success=response.stop_reason != "refusal",
            error="Claude declined the request (stop_reason: refusal)" if response.stop_reason == "refusal" else None,
            function_calls=_anthropic_calls(response.content) or None,
            context_tag=request.context_tag,
            metadata={
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "stop_reason": response.stop_reason,
            },
        )

    async def _execute_openai(self, request: AIRequest, model: AIModel) -> AIResponse:
        """Execute request using OpenAI API"""
        if not self.openai_client:
            raise RuntimeError("OpenAI client not initialized")

        start_time = asyncio.get_event_loop().time()

        if request.stream:
            raise ValueError("Unified AIResponse requires stream=False")
        caps = self.CAPABILITIES[model]
        if not 1 <= request.max_tokens <= caps.max_output_tokens:
            raise ValueError("max_tokens exceeds the model output limit")

        kwargs = {
            "model": model.value,
            "input": [{"role": "user", "content": request.prompt}],
            "max_output_tokens": request.max_tokens,
            "store": False,
        }
        if request.system_prompt:
            kwargs["instructions"] = request.system_prompt
        if model in OPENAI_REASONING_MODELS:
            effort = OPENAI_DEFAULT_EFFORT if request.reasoning_effort is None else request.reasoning_effort
            kwargs["reasoning"] = {"effort": _check_effort(effort)}
        if request.functions:
            # Responses uses flat function definitions, unlike Chat Completions.
            kwargs["tools"] = [{"type": "function", "strict": False, **func} for func in request.functions]

        response = await self.openai_client.responses.create(**kwargs)
        latency = (asyncio.get_event_loop().time() - start_time) * 1000
        calls = [
            {
                "id": item.call_id,
                "type": "function",
                "function": {"name": item.name, "arguments": item.arguments},
            }
            for item in response.output if item.type == "function_call"
        ]
        success = response.status == "completed"
        return AIResponse(
            content=response.output_text,
            model_used=model,
            provider=AIProvider.OPENAI,
            tokens_used=response.usage.total_tokens if response.usage else 0,
            latency_ms=latency,
            success=success,
            error=None if success else f"OpenAI response status: {response.status}",
            function_calls=calls or None,
            context_tag=request.context_tag,
            metadata={
                "input_tokens": response.usage.input_tokens if response.usage else 0,
                "output_tokens": response.usage.output_tokens if response.usage else 0,
                "finish_reason": response.status,
                "response_id": response.id,
            },
        )

    def get_model_capabilities(self, model: AIModel) -> ModelCapabilities:
        """Get capabilities for a specific model"""
        return self.CAPABILITIES[model]

    def get_available_models(self) -> List[AIModel]:
        """Get models that both exist in the provider catalog and are enabled."""
        return [model for model, caps in self.CAPABILITIES.items() if caps.routable]

    def enable_model(self, model: AIModel):
        """Enable routing for a model whose provider existence is verified."""
        if model not in self.CAPABILITIES:
            return
        caps = self.CAPABILITIES[model]
        if not caps.available or not caps.verified_on or caps.verified_source == "unverified":
            raise ValueError(
                f"Cannot enable unverified or provider-unavailable model: {model.value}"
            )
        caps.enabled = True
        logger.info(f"✅ Model {model.value} enabled")

    def disable_model(self, model: AIModel):
        """Disable routing without erasing the provider/catalog fact."""
        if model in self.CAPABILITIES:
            self.CAPABILITIES[model].enabled = False
            logger.info(f"⚠️  Model {model.value} disabled")


# Global instance for easy access
unified_ai = UnifiedAIInterface()
