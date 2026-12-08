"""Timetable adapters for the three configured, non-streaming model services.

HTTP mechanics are injected. These adapters only build provider requests,
recognize complete final text, and decode it through the common JSON boundary.
They do not confirm domain facts or determine timetable feasibility.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
import json
from urllib.parse import quote

from taip.ai_integration.cloudflare_rows import build_cloudflare_rows
from taip.ai_integration.config import (
    GEMINI_FLASH_MODEL, GEMMA_MODEL, GROQ_GPT_OSS_MODELS, GROQ_QWEN_MODEL,
    ProviderConfig, ProviderKind, provider_quota_key,
)
from taip.ai_integration.errors import (
    AIConfigurationError, AIProviderError, AIResponseError, provider_error_for_status,
)
from taip.ai_integration.http_transport import JSONTransport
from taip.ai_integration.monitoring import (
    InvocationObserver, capture_provider_response, capture_quota_settlement_pending, monitor_ai_call,
)
from taip.ai_integration.prompts import (
    PromptMessages, build_extraction_prompt, build_solution_prompt,
)
from taip.ai_integration.rate_limits import RateLimiter, RateLimitPort
from taip.ai_integration.request_guard import (
    measure_request, validate_domain_input, validate_lesson_budget, validate_source_prompt,
)
from taip.ai_integration.response_codec import parse_extraction_response, parse_solution_response
from taip.ai_integration.response_schema import (
    extraction_json_schema, groq_response_schema, solution_json_schema,
)
from taip.ai_integration.settlement import SettlementPendingError, settlements
from taip.ai_integration.telemetry import GenerationParameters, parse_provider_usage
from taip.common.timetable_contracts import (
    ExtractionProposal, OriginalProblem, TimetableData, TimetableProblemSnapshot, TimetableSolution,
)


@dataclass(frozen=True, slots=True)
class ProviderCompletion:
    """Final model text and the identity actually reported by its service."""

    text: str = field(repr=False)
    returned_model_id: str | None = None


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise AIProviderError("invalid_envelope")
    return value


def _single_result(value: object) -> dict[str, object]:
    if not isinstance(value, list) or len(value) != 1:
        raise AIProviderError("invalid_envelope")
    return _object(value[0])


def _optional_string(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise AIProviderError("invalid_envelope")
    try:
        if len(value.encode("utf-8")) > 512 or any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise AIProviderError("invalid_envelope")
    except UnicodeError:
        raise AIProviderError("invalid_envelope") from None
    return value


def _raise_envelope_error(error: object) -> None:
    if isinstance(error, dict):
        code = error.get("code")
        if type(code) is int and 400 <= code <= 599:
            raise provider_error_for_status(code)
    raise AIProviderError("provider_error")


def _gemini_text(candidate: dict[str, object]) -> str | None:
    content = candidate.get("content")
    if not isinstance(content, dict) or not isinstance(content.get("parts"), list):
        return None
    text_parts = []
    for part in content["parts"]:
        if not isinstance(part, dict) or type(part.get("thought", False)) is not bool:
            return None
        if part.get("thought", False):
            continue
        if not isinstance(part.get("text"), str):
            return None
        text_parts.append(part["text"])
    return "".join(text_parts)


def _qwen_solve_output_limit(data: TimetableData, ceiling: int) -> int:
    """Reserve final assignment JSON within the free profile's solve allowance."""
    # One token per escaped ASCII byte is conservative for an identifier,
    # including punctuation, non-ASCII names and embedded quotes.
    slot_width = max((len(json.dumps(slot.slot_id)) for slot in data.time_slots), default=0)
    room_width = max((len(json.dumps(room.room_id)) for room in data.rooms), default=0)
    # Allow for four field names, JSON punctuation, occurrence and whitespace
    # on every assignment, plus the outer object and some formatting headroom.
    estimated = 128
    for requirement in data.requirements:
        count = max(0, requirement.sessions_per_week)
        row_budget = 32 + len(json.dumps(requirement.requirement_id)) + slot_width + room_width
        estimated += count * row_budget
    return min(ceiling, 1000, max(512, estimated))


class TimetableAIAdapter(ABC):
    """Share canonical operations while concrete subclasses adapt REST formats."""

    __slots__ = ("_config", "_transport", "_observer", "_limiter", "_quota_key")
    _provider_kind: ProviderKind

    def __init__(
        self, config: ProviderConfig, transport: JSONTransport, *,
        observer: InvocationObserver | None = None,
        limiter: RateLimitPort | None = None,
    ) -> None:
        if not isinstance(config, ProviderConfig):
            raise AIConfigurationError("config")
        if config.provider is not self._provider_kind:
            raise AIConfigurationError("provider")
        if observer is not None and not callable(observer):
            raise AIConfigurationError("observer")
        self._config = config
        self._transport = transport
        self._observer = observer
        self._limiter = limiter if limiter is not None else RateLimiter()
        self._quota_key = provider_quota_key(config)

    @property
    def model_id(self) -> str:
        return self._config.model_id

    @property
    def config(self) -> ProviderConfig:
        return self._config

    @property
    def provider_name(self) -> str:
        return self._config.provider.value

    @property
    def requested_model_id(self) -> str:
        return self._config.api_model_id

    @property
    def invocation_observer(self) -> InvocationObserver | None:
        return self._observer

    @monitor_ai_call("extract")
    def extract(self, problem: OriginalProblem) -> ExtractionProposal:
        max_output_tokens = self._config.max_output_tokens
        self._capture_generation_parameters(max_output_tokens)
        validate_source_prompt(problem.prompt, max_bytes=self._config.max_prompt_bytes)
        messages = build_extraction_prompt(problem, include_schema=not self._config.use_json_schema)
        if self._provider_kind is ProviderKind.CLOUDFLARE:
            messages = replace(messages, system=(
                "For every stated weekly teaching demand, create one requirements entry linking class_id, "
                "subject_id and teacher_id to the matching entities. Resolve a teacher's unambiguous reference "
                "to the preceding subject. Convert the stated frequency to sessions_per_week: one lesson per week is 1. "
                "Put each available school period in time_slots. Never mark an available period unavailable. "
                "If no additional rules are stated, return an empty constraints array.\n" + messages.system
            ))
        native_schema = extraction_json_schema() if self._config.use_json_schema else None
        completion = self._request(messages, native_schema, max_output_tokens)
        capture_provider_response(
            raw_response=completion.text, returned_model_id=completion.returned_model_id,
        )
        return parse_extraction_response(completion.text, problem=problem, model_id=self.model_id)

    @monitor_ai_call("solve")
    def solve(self, snapshot: TimetableProblemSnapshot) -> TimetableSolution:
        max_output_tokens = self._config.max_output_tokens
        self._capture_generation_parameters(max_output_tokens)
        if snapshot.model_id != self.model_id:
            raise AIResponseError("model_mismatch", "$.model_id", "Snapshot belongs to another model.")
        validate_lesson_budget(snapshot.data)
        validate_domain_input(snapshot.data, max_bytes=self._config.max_input_bytes)
        if self._provider_kind is ProviderKind.GROQ and self.requested_model_id == GROQ_QWEN_MODEL:
            max_output_tokens = _qwen_solve_output_limit(snapshot.data, max_output_tokens)
            self._capture_generation_parameters(max_output_tokens)
        if self._provider_kind is ProviderKind.CLOUDFLARE and self._config.use_json_schema:
            rows = build_cloudflare_rows(snapshot.data)
            if rows is not None:
                completion = self._request(rows.messages, rows.schema, max_output_tokens)
                capture_provider_response(raw_response=completion.text, returned_model_id=completion.returned_model_id)
                return rows.decode(completion.text, snapshot, self.model_id)
        messages = build_solution_prompt(snapshot, include_schema=not self._config.use_json_schema)
        native_schema = solution_json_schema() if self._config.use_json_schema else None
        if self._provider_kind is ProviderKind.CLOUDFLARE and native_schema is not None:
            lesson_count = sum(max(0, requirement.sessions_per_week) for requirement in snapshot.data.requirements)
            native_schema["properties"]["assignments"].update(minItems=lesson_count, maxItems=lesson_count)
            messages = replace(messages, system=(
                f"{messages.system}\nReturn exactly {lesson_count} assignments, one for each confirmed lesson occurrence."
            ))
        completion = self._request(messages, native_schema, max_output_tokens)
        capture_provider_response(
            raw_response=completion.text, returned_model_id=completion.returned_model_id,
        )
        return parse_solution_response(completion.text, snapshot=snapshot, model_id=self.model_id)

    def _capture_generation_parameters(self, max_output_tokens: int) -> None:
        use_model_default = self._provider_kind is ProviderKind.OPENAI or (
            self._provider_kind is ProviderKind.GEMINI and self.requested_model_id == GEMINI_FLASH_MODEL
        )
        capture_provider_response(generation_parameters=GenerationParameters(
            temperature=None if use_model_default else self._config.temperature,
            max_output_tokens=max_output_tokens,
            use_json_schema=self._config.use_json_schema,
        ))

    def _post(self, url: str, headers: dict[str, str], body: dict[str, object], max_output_tokens: int) -> dict[str, object]:
        size = measure_request(body, max_bytes=self._config.max_request_bytes)
        try:
            permit = settlements.acquire(
                self._limiter, self._quota_key, policy=self._config.rate_limits,
                estimated_tokens=size + max_output_tokens + 128,
                provider=self.provider_name, model_id=self.model_id,
            )
        except SettlementPendingError:
            capture_quota_settlement_pending()
            raise
        usage = None
        cooldown = None
        try:
            response = self._transport.post(
                url=url, headers=headers, body=body,
                timeout_seconds=self._config.timeout_seconds,
                max_response_bytes=self._config.max_response_bytes,
            )
            envelope = _object(response)
            usage = parse_provider_usage(self._config.provider, envelope)
            model = _optional_string(envelope.get("modelVersion" if self._provider_kind is ProviderKind.GEMINI else "model"))
            capture_provider_response(
                returned_model_id=model if isinstance(model, str) and model.strip() else None,
                usage=usage,
            )
            if "error" in envelope:
                _raise_envelope_error(envelope["error"])
            return envelope
        except AIProviderError as error:
            if error.code == "rate_limit" or (error.code == "model_overloaded" and error.status_code == 429):
                cooldown = 60.0 if error.retry_after_seconds is None else error.retry_after_seconds
            elif error.code in ("provider_unavailable", "model_overloaded"):
                cooldown = error.retry_after_seconds
            raise
        finally:
            if not permit.finish(actual_tokens=usage.total_tokens if usage else None,
                                 cooldown_seconds=cooldown):
                capture_quota_settlement_pending()

    @abstractmethod
    def _request(
        self, messages: PromptMessages, schema: dict[str, object] | None,
        max_output_tokens: int,
    ) -> ProviderCompletion:
        """Adapt one provider's request and final-response envelope."""


class GeminiTimetableAdapter(TimetableAIAdapter):
    __slots__ = ()
    _provider_kind = ProviderKind.GEMINI

    def _request(
        self, messages: PromptMessages, schema: dict[str, object] | None,
        max_output_tokens: int,
    ) -> ProviderCompletion:
        generation: dict[str, object] = {"maxOutputTokens": max_output_tokens}
        if self.requested_model_id == GEMMA_MODEL:
            generation["responseMimeType"] = "application/json"
            if schema is not None:
                generation["responseJsonSchema"] = schema
            generation["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        else:
            output_format: dict[str, object] = {"mimeType": "APPLICATION_JSON"}
            if schema is not None:
                output_format["schema"] = schema
            generation["responseFormat"] = {"text": output_format}
        if self.requested_model_id == GEMINI_FLASH_MODEL:
            # Flash 3.6 ignores temperature. Its default medium reasoning can
            # exhaust the output cap before returning the requested JSON.
            generation["thinkingConfig"] = {"thinkingLevel": "MINIMAL" if messages.operation == "extract" else "LOW"}
        else:
            generation["temperature"] = self._config.temperature
        body = {
            "systemInstruction": {"parts": [{"text": messages.system}]},
            "contents": [{"role": "user", "parts": [{"text": messages.user}]}],
            "generationConfig": generation,
        }
        model_path = quote(self._config.api_model_id, safe="")
        envelope = self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_path}:generateContent",
            {"x-goog-api-key": self._config.api_key, "Content-Type": "application/json"}, body, max_output_tokens,
        )
        feedback = envelope.get("promptFeedback")
        if feedback is not None and _object(feedback).get("blockReason"):
            raise AIProviderError("provider_refusal")
        candidate = _single_result(envelope.get("candidates"))
        text = _gemini_text(candidate)
        capture_provider_response(raw_response=text)
        reason = candidate.get("finishReason")
        if reason in ("MAX_TOKENS", "CONTINUATION"):
            raise AIProviderError("output_truncated")
        if reason in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"):
            raise AIProviderError("provider_refusal")
        if reason != "STOP":
            raise AIProviderError("invalid_envelope")
        if text is None or not text.strip():
            raise AIProviderError("invalid_envelope")
        return ProviderCompletion(text, _optional_string(envelope.get("modelVersion")))


class _ChatTimetableAdapter(TimetableAIAdapter):
    __slots__ = ()
    _endpoint: str

    _max_tokens_field = "max_completion_tokens"

    def _output_format(self, schema: dict[str, object] | None) -> dict[str, object]:
        if schema is None:
            return {"type": "json_object"}
        provider_schema = groq_response_schema(schema) if self._provider_kind is ProviderKind.GROQ else schema
        return {"type": "json_schema", "json_schema": {
            "name": "timetable_response", "strict": True, "schema": provider_schema,
        }}

    def _request(
        self, messages: PromptMessages, schema: dict[str, object] | None,
        max_output_tokens: int,
    ) -> ProviderCompletion:
        body: dict[str, object] = {
            "model": self._config.api_model_id,
            "messages": [
                {"role": "system", "content": messages.system},
                {"role": "user", "content": messages.user},
            ],
            "stream": False,
            self._max_tokens_field: max_output_tokens,
            "response_format": self._output_format(schema),
        }
        if self._provider_kind is ProviderKind.OPENAI:
            if self._config.api_model_id == "gpt-6-luna":
                body["reasoning_effort"] = "none"
            body["service_tier"] = "default"
            body["store"] = False
        else:
            body["temperature"] = self._config.temperature
            if self._provider_kind is ProviderKind.GROQ and self._config.api_model_id in GROQ_GPT_OSS_MODELS:
                body["reasoning_effort"] = "low"
                body["include_reasoning"] = False
            elif self._provider_kind is ProviderKind.GROQ and self._config.api_model_id == GROQ_QWEN_MODEL:
                body["reasoning_effort"] = "none"
        envelope = self._post(self._endpoint, {
            "Authorization": f"Bearer {self._config.api_key}", "Content-Type": "application/json",
        }, body, max_output_tokens)
        choice = _single_result(envelope.get("choices"))
        partial_message = choice.get("message")
        if isinstance(partial_message, dict) and isinstance(partial_message.get("content"), str):
            capture_provider_response(raw_response=partial_message["content"])
        if "error" in choice:
            _raise_envelope_error(choice["error"])
        message = _object(choice.get("message"))
        if message.get("refusal"):
            raise AIProviderError("provider_refusal")
        reason = choice.get("finish_reason")
        if reason == "length":
            raise AIProviderError("output_truncated")
        if reason == "content_filter":
            raise AIProviderError("provider_refusal")
        if reason == "error":
            raise AIProviderError("provider_error")
        if reason != "stop":
            raise AIProviderError("invalid_envelope")
        text = message.get("content")
        if not isinstance(text, str) or not text.strip():
            raise AIProviderError("invalid_envelope")
        if message.get("tool_calls") or message.get("function_call"):
            raise AIProviderError("invalid_envelope")
        return ProviderCompletion(text, _optional_string(envelope.get("model")))


class GroqTimetableAdapter(_ChatTimetableAdapter):
    __slots__ = ()
    _provider_kind = ProviderKind.GROQ
    _endpoint = "https://api.groq.com/openai/v1/chat/completions"


class OpenAITimetableAdapter(_ChatTimetableAdapter):
    __slots__ = ()
    _provider_kind = ProviderKind.OPENAI
    _endpoint = "https://api.openai.com/v1/chat/completions"


class CloudflareTimetableAdapter(_ChatTimetableAdapter):
    __slots__ = ()
    _provider_kind = ProviderKind.CLOUDFLARE
    _max_tokens_field = "max_tokens"

    @property
    def _endpoint(self) -> str:
        return f"https://api.cloudflare.com/client/v4/accounts/{self._config.account_id}/ai/v1/chat/completions"

    def _output_format(self, schema: dict[str, object] | None) -> dict[str, object]:
        if schema is None:
            return {"type": "json_object"}
        return {"type": "json_schema", "json_schema": schema}
