from __future__ import annotations

import json
import time
from dataclasses import dataclass

import pytest
from tests.compiler_support import EmptySearch, snapshot_for

from knot_base.application.compiler_inference import build_inference_preview, infer
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.domain.compilation import CompilationLimits, InferenceProfile
from knot_base.domain.records import LLMReply, LLMRequest
from knot_base.domain.results import Err, Ok


@dataclass
class FakeLLM:
    replies: list[LLMReply]
    calls: int = 0
    texts: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.texts = []

    def complete(self, request: LLMRequest):
        self.calls += 1
        self.texts.append(request.text)
        if not self.replies:
            return Err(__import__("knot_base.domain.results", fromlist=["Error"]).Error("UNAVAILABLE"))
        return Ok(self.replies.pop(0))


def _topics(snapshot: object):  # type: ignore[no-untyped-def]
    result = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(result, Ok)
    return result.value


def _profile(**overrides: object) -> InferenceProfile:
    values = {
        "name": "openai-local",
        "base_origin": "http://127.0.0.1:11434",
        "model": "local-model",
        "model_revision": "rev-1",
        "max_requests": 4,
    }
    values.update(overrides)
    return InferenceProfile(**values)  # type: ignore[arg-type]


def _valid_reply(topic_key: str, evidence: tuple[str, ...] = ()) -> LLMReply:
    payload = {
        "suggestions": [
            {
                "kind": "action",
                "topic_key": topic_key,
                "action": "CREATE",
                "evidence_keys": list(evidence),
                "confidence": 0.4,
            }
        ]
    }
    return LLMReply(json.dumps(payload), "local-model")


def test_preview_prepares_bounded_attempts_without_sending() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile(), secret="sk-supersecretvalue")
    assert preview.attempts
    assert len(preview.attempts) <= preview.budget.max_requests
    assert all(attempt.body for attempt in preview.attempts)
    assert all(len(attempt.body) <= preview.budget.max_input_bytes for attempt in preview.attempts)
    assert all(b"sk-supersecretvalue" not in attempt.body for attempt in preview.attempts)
    assert len({attempt.digest for attempt in preview.attempts}) == len(preview.attempts)


def test_missing_consent_never_calls_provider() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile())
    provider = FakeLLM([])
    allowed_topics = frozenset(topic.group.key for topic in topics)
    result = infer(
        preview,
        (),
        preview.budget,
        provider,
        allowed_topics=allowed_topics,
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_REQUIRED"
    assert provider.calls == 0


def test_authorized_first_attempt_returns_only_validated_suggestions() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile())
    first = preview.attempts[0]
    provider = FakeLLM([_valid_reply(topics[0].group.key)])
    allowed_topics = frozenset(topic.group.key for topic in topics)
    result = infer(
        preview,
        (first.digest,),
        preview.budget,
        provider,
        allowed_topics=allowed_topics,
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Ok), result
    assert provider.calls == 1
    assert result.value[0].action == "CREATE"


def test_retry_digest_alone_does_not_bypass_first_attempt() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile())
    retry = next(attempt for attempt in preview.attempts if attempt.ordinal == 2)
    provider = FakeLLM([_valid_reply(topics[0].group.key)])
    result = infer(
        preview,
        (retry.digest,),
        preview.budget,
        provider,
        allowed_topics=frozenset(topic.group.key for topic in topics),
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_REQUIRED"
    assert provider.calls == 0


def test_malicious_or_unknown_suggestion_is_rejected() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile())
    bad = LLMReply(
        json.dumps(
            {
                "suggestions": [
                    {
                        "kind": "action",
                        "topic_key": topics[0].group.key,
                        "action": "CREATE",
                        "files": ["/etc/passwd"],
                    }
                ]
            }
        ),
        "local-model",
    )
    provider = FakeLLM([bad])
    result = infer(
        preview,
        (preview.attempts[0].digest,),
        preview.budget,
        provider,
        allowed_topics=frozenset(topic.group.key for topic in topics),
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"


def test_cost_reservation_refuses_an_over_budget_attempt() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    profile = _profile(
        name="deepseek",
        base_origin="https://api.example.invalid",
        max_cost_micros=1,
        cost_micros_per_request=10,
        cost_micros_per_output_token=0,
    )
    preview = build_inference_preview(snapshot, topics, profile)
    provider = FakeLLM([])
    result = infer(
        preview,
        (preview.attempts[0].digest,),
        preview.budget,
        provider,
        allowed_topics=frozenset(topic.group.key for topic in topics),
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Err)
    assert result.error.code == "POLICY_DENIED"
    assert provider.calls == 0


def _blocking_transport(request: object) -> tuple[int, dict[str, str], bytes]:
    del request
    time.sleep(5)
    return 200, {}, b""


def test_supervised_transport_is_killed_at_its_deadline() -> None:
    from knot_base.adapters.llm_http import TransportRequest, run_supervised

    with pytest.raises(OSError):
        run_supervised(_blocking_transport, TransportRequest("http://127.0.0.1/x", b"{}", ()), 0.05)


def test_http_adapter_sends_exact_body_and_rejects_redirects() -> None:
    from knot_base.adapters.llm_http import HttpChatCompletions, TransportRequest

    profile = _profile()
    captured: list[TransportRequest] = []

    def transport(request: TransportRequest) -> tuple[int, dict[str, str], bytes]:
        captured.append(request)
        response = {
            "model": "local-model",
            "choices": [{"message": {"content": '{"suggestions": []}'}}],
        }
        return 200, {"content-type": "application/json"}, json.dumps(response).encode()

    provider = HttpChatCompletions(profile, api_key="sk-test", transport=transport)
    body = json.dumps({"model": "local-model", "max_tokens": 10, "messages": [{"role": "user", "content": "x"}]})
    result = provider.complete(LLMRequest(text=body, model="local-model", max_tokens=10))
    assert isinstance(result, Ok), result
    assert captured[0].body == body.encode()
    assert ("Authorization", "Bearer sk-test") in captured[0].headers

    def redirect(request: TransportRequest) -> tuple[int, dict[str, str], bytes]:
        del request
        return 302, {"location": "https://example.com"}, b""

    redirected = HttpChatCompletions(profile, transport=redirect)
    assert isinstance(redirected.complete(LLMRequest(body, "local-model", 10)), Err)


def test_duplicate_json_keys_are_rejected() -> None:
    snapshot = snapshot_for()
    topics = _topics(snapshot)
    preview = build_inference_preview(snapshot, topics, _profile())
    bad = LLMReply('{"suggestions": [], "suggestions": []}', "local-model")
    provider = FakeLLM([bad])
    result = infer(
        preview,
        (preview.attempts[0].digest,),
        preview.budget,
        provider,
        allowed_topics=frozenset(topic.group.key for topic in topics),
        allowed_evidence=frozenset(),
    )
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"
