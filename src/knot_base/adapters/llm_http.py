"""Bounded stdlib HTTP chat-completions client for the optional compiler profile.

No proprietary SDK, redirect, proxy, streaming or tool call is supported. The transport is
injectable so the installed compiler can be tested without sockets; runtime errors never
carry endpoints, headers, bodies or source excerpts.
"""

from __future__ import annotations

import http.client
import json
import multiprocessing
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from knot_base.domain.compilation import InferenceProfile
from knot_base.domain.records import LLMReply, LLMRequest
from knot_base.domain.results import Result, err, ok

MAX_RESPONSE_BYTES = 64 * 1024
DEFAULT_TIMEOUT_SECONDS = 10.0
_RETRYABLE_STATUS = frozenset({429, 502, 503, 504})


@dataclass(frozen=True, slots=True)
class TransportRequest:
    url: str
    body: bytes
    headers: tuple[tuple[str, str], ...]


type Transport = Callable[[TransportRequest], tuple[int, dict[str, str], bytes]]


def _validate_endpoint(profile: InferenceProfile) -> str:
    base = profile.base_origin.rstrip("/")
    endpoint = f"{base}/v1/chat/completions" if profile.name == "openai-local" else f"{base}/chat/completions"
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("invalid inference endpoint")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("inference endpoints cannot embed credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("inference endpoints cannot carry query or fragment data")
    if profile.name == "openai-local" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("local inference must use a loopback origin")
    if profile.name == "deepseek" and parsed.scheme != "https":
        raise ValueError("remote inference must use HTTPS")
    return endpoint


def _default_transport(request: TransportRequest) -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(request.url)
    host = parsed.hostname
    if host is None:
        raise OSError("missing host")
    port = parsed.port
    path = parsed.path or "/"
    if parsed.scheme == "https":
        connection: http.client.HTTPConnection = http.client.HTTPSConnection(
            host,
            port,
            timeout=DEFAULT_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )
    else:
        connection = http.client.HTTPConnection(host, port, timeout=DEFAULT_TIMEOUT_SECONDS)
    try:
        connection.request("POST", path, body=request.body, headers=dict(request.headers))
        response = connection.getresponse()
        status = response.status
        headers = {name.lower(): value for name, value in response.getheaders()}
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES:
            raise OSError("response too large")
        return status, headers, payload
    finally:
        connection.close()


def _child_send(connection: Any, function: Transport, request: TransportRequest) -> None:
    try:
        status, headers, body = function(request)
        connection.send(("ok", status, headers, body))
    except BaseException as exc:
        connection.send(("error", type(exc).__name__))
    finally:
        connection.close()


def run_supervised(
    function: Transport,
    request: TransportRequest,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[int, dict[str, str], bytes]:
    """Run one transport call in a killable child so a blocked socket cannot hang CLI."""

    context = multiprocessing.get_context("fork")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_child_send, args=(child, function, request), daemon=True)
    process.start()
    child.close()
    try:
        if not parent.poll(timeout):
            raise OSError("transport deadline exceeded")
        message = parent.recv()
    finally:
        if process.is_alive():
            process.terminate()
            process.join(2.0)
        parent.close()
        process.join(0.1)
    if not isinstance(message, tuple) or not message or message[0] != "ok":
        raise OSError("transport failed")
    _kind, status, headers, body = message
    if type(status) is not int or not isinstance(headers, dict) or not isinstance(body, bytes):
        raise OSError("transport returned an invalid result")
    return status, headers, body


def _supervised_default_transport(request: TransportRequest) -> tuple[int, dict[str, str], bytes]:
    return run_supervised(_default_transport, request, DEFAULT_TIMEOUT_SECONDS)


class HttpChatCompletions:
    """Sequential, non-streaming chat-completions provider with exact-body sends."""

    def __init__(
        self,
        profile: InferenceProfile,
        *,
        api_key: str | None = None,
        transport: Transport | None = None,
    ) -> None:
        self._profile = profile
        self._endpoint = _validate_endpoint(profile)
        self._api_key = api_key
        self._transport = transport if transport is not None else _supervised_default_transport

    def complete(self, request: LLMRequest) -> Result[LLMReply]:
        if request.model != self._profile.model:
            return err("INVALID_ARGUMENT")
        body = request.text.encode("utf-8")
        if not body or len(body) > self._profile.max_input_bytes:
            return err("INVALID_ARGUMENT")
        try:
            payload = json.loads(request.text)
        except (json.JSONDecodeError, ValueError):
            return err("INVALID_ARGUMENT")
        if not isinstance(payload, dict) or payload.get("model") != self._profile.model:
            return err("INVALID_ARGUMENT")
        max_tokens = payload.get("max_tokens")
        if type(max_tokens) is not int or max_tokens <= 0 or max_tokens > self._profile.max_output_tokens:
            return err("INVALID_ARGUMENT")
        headers = [
            ("Content-Type", "application/json"),
            ("Accept", "application/json"),
        ]
        if self._api_key:
            headers.append(("Authorization", f"Bearer {self._api_key}"))
        try:
            status, response_headers, response_body = self._transport(
                TransportRequest(self._endpoint, body, tuple(headers))
            )
        except (OSError, TimeoutError, ssl.SSLError):
            return err("UNAVAILABLE", retryable=True)
        if len(response_body) > MAX_RESPONSE_BYTES:
            return err("INVALID_ARGUMENT")
        if status != 200:
            return err("UNAVAILABLE", retryable=status in _RETRYABLE_STATUS)
        content_type = response_headers.get("content-type", "")
        if "application/json" not in content_type.lower():
            return err("INVALID_ARGUMENT")
        try:
            decoded = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return err("INVALID_ARGUMENT")
        if not isinstance(decoded, dict):
            return err("INVALID_ARGUMENT")
        model = decoded.get("model")
        if not isinstance(model, str) or model != self._profile.model:
            return err("INVALID_ARGUMENT")
        choices = decoded.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            return err("INVALID_ARGUMENT")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            return err("INVALID_ARGUMENT")
        if message.get("tool_calls") or message.get("function_call"):
            return err("INVALID_ARGUMENT")
        content = message.get("content")
        if not isinstance(content, str) or not content or len(content.encode("utf-8")) > 4096:
            return err("INVALID_ARGUMENT")
        return ok(LLMReply(content, model))


__all__ = [
    "MAX_RESPONSE_BYTES",
    "HttpChatCompletions",
    "Transport",
    "TransportRequest",
    "run_supervised",
]
