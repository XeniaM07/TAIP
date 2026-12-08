"""Reusable synchronous JSON transport with explicit, bounded HTTP behavior."""

from collections.abc import Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
from types import TracebackType
from time import monotonic
from typing import Protocol

import httpx

from taip.ai_integration.errors import AIProviderError, provider_error_for_status


class JSONTransport(Protocol):
    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        body: Mapping[str, object],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> dict[str, object]: ...


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
            seconds = max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def _decode_envelope(content: bytes) -> dict[str, object]:
    try:
        result = json.loads(
            content.decode("utf-8"), object_pairs_hook=_json_object,
            parse_constant=_reject_constant, parse_float=_finite_float,
        )
    except (ValueError, RecursionError):
        raise AIProviderError("invalid_envelope") from None
    if not isinstance(result, dict):
        raise AIProviderError("invalid_envelope")
    return result


def _read_bounded_envelope(
    response: httpx.Response, *, deadline: float, max_bytes: int,
) -> dict[str, object]:
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding != "identity":
        raise AIProviderError("unsupported_encoding")
    content = bytearray()
    for chunk in response.iter_bytes():
        if monotonic() >= deadline:
            raise AIProviderError("timeout")
        if len(content) + len(chunk) > max_bytes:
            raise AIProviderError("response_too_large")
        content.extend(chunk)
    return _decode_envelope(bytes(content))


def _vendor_error(response: httpx.Response, deadline: float, max_bytes: int) -> dict[str, object]:
    try:
        envelope = _read_bounded_envelope(response, deadline=deadline, max_bytes=min(8192, max_bytes))
    except (AIProviderError, httpx.RequestError):
        return {}
    error = envelope.get("error")
    if isinstance(error, dict):
        return error
    if response.request.url.host == "api.cloudflare.com":
        errors = envelope.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            return errors[0]
    return {}


def _response_error(response: httpx.Response, *, deadline: float, max_bytes: int) -> AIProviderError:
    host = response.request.url.host
    retry_after = _retry_after(response.headers.get("Retry-After"))
    if response.status_code == 503 and host == "generativelanguage.googleapis.com":
        error = _vendor_error(response, deadline, max_bytes)
        message = error.get("message")
        if error.get("status") == "UNAVAILABLE" and isinstance(message, str) and "high demand" in message.lower():
            return AIProviderError("model_overloaded", status_code=503, retry_after_seconds=retry_after)
    if response.status_code == 429 and host == "api.cloudflare.com":
        code = _vendor_error(response, deadline, max_bytes).get("code")
        if code in (3036, "3036"):
            return AIProviderError("quota_exceeded", status_code=429)
        if code in (3040, "3040"):
            return AIProviderError("model_overloaded", status_code=429, retry_after_seconds=retry_after)
    # OpenAI uses HTTP 429 for both throttling and exhausted account credit.
    if response.status_code == 429 and host == "api.openai.com":
        error = _vendor_error(response, deadline, max_bytes)
        code = error.get("code")
        if code == "credit_balance_exhausted":
            return AIProviderError("credit_balance_exhausted", status_code=429)
        if code in ("organization_spend_limit_exceeded", "project_spend_limit_exceeded",
                    "api_key_spend_limit_exceeded"):
            return AIProviderError("spend_limit_exceeded", status_code=429)
        if code in ("insufficient_quota", "billing_hard_limit_reached", "organization_usage_limit_exceeded") or error.get("type") == "insufficient_quota":
            return AIProviderError("quota_exceeded", status_code=429)
    return provider_error_for_status(response.status_code, retry_after_seconds=retry_after)


class HTTPJSONTransport:
    """Own one connection pool; never retry, redirect, or use ambient proxies.

    HTTPX bounds each blocking phase by the timeout. Elapsed-time checks stop
    streaming after three timeout intervals; one pending read may add at most
    one interval. Identity encoding avoids an unbounded
    decompression allocation before the response byte limit can be checked.
    """

    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            transport=transport if transport is not None else httpx.HTTPTransport(
                retries=0, trust_env=False,
            ),
            follow_redirects=False,
            trust_env=False,
        )

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        body: Mapping[str, object],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> dict[str, object]:
        request_headers = httpx.Headers(headers)
        request_headers["Accept-Encoding"] = "identity"
        deadline = monotonic() + 3 * timeout_seconds
        try:
            with self._client.stream(
                "POST", url, headers=request_headers, json=dict(body),
                timeout=timeout_seconds, follow_redirects=False,
            ) as response:
                if monotonic() >= deadline:
                    raise AIProviderError("timeout")
                if not 200 <= response.status_code <= 299:
                    raise _response_error(response, deadline=deadline, max_bytes=max_response_bytes)
                return _read_bounded_envelope(response, deadline=deadline, max_bytes=max_response_bytes)
        except httpx.TimeoutException:
            raise AIProviderError("timeout") from None
        except httpx.RequestError:
            raise AIProviderError("network_error") from None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "HTTPJSONTransport":
        return self

    def __exit__(
        self, exception_type: type[BaseException] | None,
        exception: BaseException | None, traceback: TracebackType | None,
    ) -> None:
        self.close()
