"""Remote providers: wire formats, error mapping, the no-redirect and size
rules, retries, key handling, and the consent gate in the pipeline."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from conftest import PAGE_TEXT, StubProvider
from PIL import Image

from rewriteocr.core.models import PageHints, RegionHints
from rewriteocr.core.pdf_io import sha256_of_file
from rewriteocr.core.sidecar import SidecarDB
from rewriteocr.engines.base import (
    EgressNotConsentedError,
    RemoteAuthError,
    RemoteBadRequestError,
    RemoteNetworkError,
    RemoteRateLimitError,
    RemoteRefusalError,
    RemoteResponseError,
    RemoteServerError,
)
from rewriteocr.engines.remote import engine as engine_mod
from rewriteocr.engines.remote.anthropic_native import AnthropicTransport
from rewriteocr.engines.remote.engine import RemoteEngine, RemoteSelection, build_transport
from rewriteocr.engines.remote.secrets import MemorySecretStore, key_account
from rewriteocr.engines.remote.transport import RemoteText
from rewriteocr.jobs.control import JobCancelled, JobControl
from rewriteocr.modelmgr.providers import get_provider, load_providers
from rewriteocr.pipeline.extract import (
    ExtractOptions,
    NullReporter,
    extract_document,
    run_triage,
)

API_KEY = "sk-test-0123456789-very-secret"
PNG = b"\x89PNG fake page bytes"


def _no_cancel() -> None:
    pass


@pytest.fixture
def stub():
    server = StubProvider()
    yield server
    server.close()


def _selection(provider_id: str, base_url: str, model: str = "test-model") -> RemoteSelection:
    return RemoteSelection(get_provider(provider_id), base_url, model, API_KEY)


def _with_limits(**overrides):
    provider = get_provider("openai-compatible")
    return replace(provider, limits=replace(provider.limits, **overrides))


def _openai(stub):
    return build_transport(_selection("openai-compatible", stub.base_url + "/v1"))


def _completion(text: str, finish: str = "stop") -> dict:
    return {
        "model": "served-model",
        "choices": [{"message": {"content": text}, "finish_reason": finish}],
    }


# -- provider registry ------------------------------------------------------


def test_bundled_providers_cover_the_three_adapters_and_need_no_local_knobs():
    providers = {p.id: p for p in load_providers()}
    assert {p.adapter for p in providers.values()} == {
        "openai_compat", "anthropic", "mistral_ocr"
    }
    assert providers["anthropic"].default_model == "claude-opus-5-5"
    assert not providers["anthropic"].base_url_editable
    assert providers["openai-compatible"].base_url_editable
    for provider in providers.values():
        assert not provider.capabilities.penalty_retry
        assert provider.limits.max_response_bytes > 0 and provider.limits.timeout_s > 0


# -- OpenAI-compatible ------------------------------------------------------


def test_openai_request_carries_key_model_image_and_prompt(stub):
    stub.reply(200, _completion(PAGE_TEXT))
    answer = _openai(stub).transcribe(PNG, "Transcribe.", _no_cancel)
    (request,) = stub.requests
    image, text = request.body["messages"][0]["content"]
    assert request.path == "/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.body["model"] == "test-model"
    assert image["image_url"]["url"].startswith("data:image/png;base64,")
    assert text == {"type": "text", "text": "Transcribe."}
    # llama.cpp-only sampling names would be rejected by a strict server.
    assert "repeat_penalty" not in request.body and "repeat_last_n" not in request.body
    assert answer == RemoteText(PAGE_TEXT, "served-model", truncated=False)


def test_openai_length_finish_is_reported_as_truncated(stub):
    stub.reply(200, _completion("cut sh", finish="length"))
    assert _openai(stub).transcribe(PNG, "p", _no_cancel).truncated


def test_no_key_sends_no_authorization_header(stub):
    stub.reply(200, _completion("ok"))
    selection = RemoteSelection(
        get_provider("openai-compatible"), stub.base_url, "m", api_key=""
    )
    build_transport(selection).transcribe(PNG, "p", _no_cancel)
    assert "authorization" not in stub.requests[0].headers


@pytest.mark.parametrize(
    "status, error",
    [
        (401, RemoteAuthError),
        (403, RemoteAuthError),
        (400, RemoteBadRequestError),
        (404, RemoteBadRequestError),
        (429, RemoteRateLimitError),
        (500, RemoteServerError),
        (503, RemoteServerError),
    ],
)
def test_status_maps_to_an_error_that_does_not_quote_the_body(stub, status, error):
    stub.reply(status, {"error": {"type": "some_error", "message": f"about {PAGE_TEXT}"}})
    with pytest.raises(error) as raised:
        _openai(stub).transcribe(PNG, "p", _no_cancel)
    message = str(raised.value)
    assert str(status) in message and "some_error" in message
    assert PAGE_TEXT not in message and API_KEY not in message


def test_rate_limit_carries_the_retry_after_header(stub):
    stub.reply(429, {}, headers={"Retry-After": "7"})
    with pytest.raises(RemoteRateLimitError) as raised:
        _openai(stub).transcribe(PNG, "p", _no_cancel)
    assert raised.value.retry_after_s == 7.0


def test_redirect_is_not_followed_so_the_key_never_reaches_another_host(stub):
    other = StubProvider()
    try:
        stub.reply(307, b"", headers={"Location": other.base_url + "/v1/chat/completions"})
        with pytest.raises(RemoteResponseError, match="redirect"):
            _openai(stub).transcribe(PNG, "p", _no_cancel)
        assert other.requests == []
    finally:
        other.close()


def test_oversize_response_is_dropped(stub):
    provider = _with_limits(max_response_bytes=1000)
    stub.reply(200, _completion("x" * 5000))
    selection = RemoteSelection(provider, stub.base_url, "m", API_KEY)
    with pytest.raises(RemoteResponseError, match="exceeded"):
        build_transport(selection).transcribe(PNG, "p", _no_cancel)


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'{"choices": []}',
                                  b'{"choices": [{"message": {"content": 5}}]}'])
def test_malformed_response_is_a_response_error(stub, body):
    stub.reply(200, body)
    with pytest.raises(RemoteResponseError):
        _openai(stub).transcribe(PNG, "p", _no_cancel)


def test_unreachable_server_is_a_network_error():
    selection = RemoteSelection(
        get_provider("openai-compatible"), "http://127.0.0.1:9", "m", API_KEY
    )
    with pytest.raises(RemoteNetworkError):
        build_transport(selection).transcribe(PNG, "p", _no_cancel)


def test_cancel_during_the_response_abandons_the_call(stub):
    stub.reply(200, _completion("x" * 200_000))

    def cancel():
        raise JobCancelled()

    with pytest.raises(JobCancelled):
        _openai(stub).transcribe(PNG, "p", cancel)


# -- Mistral OCR ------------------------------------------------------------


def _mistral(stub):
    provider = get_provider("mistral-ocr")
    from rewriteocr.engines.remote.mistral_ocr import MistralOcrTransport

    return MistralOcrTransport(provider, stub.base_url + "/v1", provider.default_model, API_KEY)


def test_mistral_sends_a_document_and_strips_image_placeholders(stub):
    stub.reply(200, {
        "model": "mistral-ocr-2512",
        "pages": [{"index": 0, "markdown": "# Title\n\n![img-0.jpeg](img-0.jpeg)\nBody."}],
        "usage_info": {"pages_processed": 1},
    })
    answer = _mistral(stub).transcribe(PNG, "ignored prompt", _no_cancel)
    (request,) = stub.requests
    assert request.path == "/v1/ocr"
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.body["model"] == "mistral-ocr-latest"
    assert request.body["document"]["type"] == "image_url"
    assert request.body["document"]["image_url"].startswith("data:image/png;base64,")
    assert "ignored prompt" not in json.dumps(request.body)
    assert answer == RemoteText("# Title\n\nBody.", "mistral-ocr-2512")


@pytest.mark.parametrize("body", [{}, {"pages": []}, {"pages": [{"index": 0}]}, {"pages": [5]}])
def test_mistral_response_without_markdown_is_a_response_error(stub, body):
    stub.reply(200, body)
    with pytest.raises(RemoteResponseError):
        _mistral(stub).transcribe(PNG, "p", _no_cancel)


# -- Anthropic --------------------------------------------------------------


class _FakeStream:
    def __init__(self, message):
        self._message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def __iter__(self):
        return iter([object(), object()])

    def get_final_message(self):
        return self._message


class _FakeAnthropic:
    """Stands in for anthropic.Anthropic: records the request, then returns a
    scripted message or raises a scripted SDK error."""

    def __init__(self, message=None, error=None):
        self.request = None
        outer = self

        def stream(**request):
            outer.request = request
            if error is not None:
                raise error
            return _FakeStream(message)

        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=stream))


def _message(stop_reason="end_turn", text=PAGE_TEXT, model="claude-opus-5-5", category=None):
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category=category) if category else None,
        model=model,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
    )


def _claude(client) -> AnthropicTransport:
    return AnthropicTransport(get_provider("anthropic"), "claude-opus-5-5", API_KEY, client)


def test_anthropic_request_shape():
    client = _FakeAnthropic(_message())
    answer = _claude(client).transcribe(PNG, "Transcribe.", _no_cancel)
    request = client.request
    image, text = request["messages"][0]["content"]
    assert request["model"] == "claude-opus-5-5"
    assert image["type"] == "image" and image["source"]["media_type"] == "image/png"
    assert text == {"type": "text", "text": "Transcribe."}
    assert request["output_config"] == {"effort": "low"}
    assert request["fallbacks"] == "default" and request["betas"]
    # This model rejects sampling parameters and explicit thinking settings.
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(request)
    assert answer == RemoteText(PAGE_TEXT, "claude-opus-5-5", truncated=False)


def test_anthropic_reports_the_model_that_actually_answered():
    client = _FakeAnthropic(_message(model="claude-opus-4-8"))
    assert _claude(client).transcribe(PNG, "p", _no_cancel).model_served == "claude-opus-4-8"


def test_anthropic_refusal_is_not_read_as_text():
    client = _FakeAnthropic(_message(stop_reason="refusal", text="", category="cyber"))
    with pytest.raises(RemoteRefusalError, match="cyber"):
        _claude(client).transcribe(PNG, "p", _no_cancel)


def test_anthropic_max_tokens_is_truncation():
    client = _FakeAnthropic(_message(stop_reason="max_tokens", text="cut sh"))
    assert _claude(client).transcribe(PNG, "p", _no_cancel).truncated


def _sdk_error(cls, status: int, headers: dict[str, str] | None = None):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request, headers=headers or {})
    return cls(f"echo of the request: {PAGE_TEXT}", response=response, body=None)


@pytest.mark.parametrize(
    "sdk_error, ours",
    [
        (_sdk_error(anthropic.AuthenticationError, 401), RemoteAuthError),
        (_sdk_error(anthropic.PermissionDeniedError, 403), RemoteAuthError),
        (_sdk_error(anthropic.NotFoundError, 404), RemoteBadRequestError),
        (_sdk_error(anthropic.BadRequestError, 400), RemoteBadRequestError),
        (_sdk_error(anthropic.RateLimitError, 429, {"retry-after": "3"}), RemoteRateLimitError),
        (_sdk_error(anthropic.InternalServerError, 500), RemoteServerError),
        (
            anthropic.APIConnectionError(
                request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            ),
            RemoteNetworkError,
        ),
    ],
)
def test_anthropic_sdk_errors_map_without_echoing_the_request(sdk_error, ours):
    with pytest.raises(ours) as raised:
        _claude(_FakeAnthropic(error=sdk_error)).transcribe(PNG, "p", _no_cancel)
    assert PAGE_TEXT not in str(raised.value)
    if ours is RemoteRateLimitError:
        assert raised.value.retry_after_s == 3.0


def test_anthropic_cancel_between_stream_events():
    def cancel():
        raise JobCancelled()

    with pytest.raises(JobCancelled):
        _claude(_FakeAnthropic(_message())).transcribe(PNG, "p", cancel)


# -- the shared engine ------------------------------------------------------


class _ScriptedTransport:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.prompts: list[str] = []

    def transcribe(self, png, prompt, cancel):
        self.prompts.append(prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _engine(transport, provider_id="openai-compatible", cancel=_no_cancel):
    waits: list[float] = []
    engine = RemoteEngine(
        get_provider(provider_id), "example.com", transport, cancel, sleep=waits.append
    )
    return engine, waits


def _page() -> Image.Image:
    return Image.new("L", (16, 16), 255)


def test_result_carries_provider_host_and_served_model():
    engine, _ = _engine(_ScriptedTransport(RemoteText(f" {PAGE_TEXT}\n", "served-model")))
    result = engine.extract_page(_page(), PageHints())
    assert result.markdown == PAGE_TEXT
    assert result.engine_id == "remote:openai-compatible@example.com"
    assert (result.model_id, result.model_revision, result.truncated) == (
        "served-model", None, False
    )


def test_table_region_uses_the_table_prompt():
    transport = _ScriptedTransport(RemoteText("<table></table>"), RemoteText("text"))
    engine, _ = _engine(transport)
    engine.extract_region(_page(), RegionHints(kind="table"))
    engine.extract_region(_page(), RegionHints(kind="column"))
    prompt = get_provider("openai-compatible").prompt
    assert transport.prompts == [prompt.table, prompt.region]


def test_transient_failures_are_retried_with_backoff_then_succeed():
    transport = _ScriptedTransport(
        RemoteServerError("500"), RemoteNetworkError("down"), RemoteText("ok")
    )
    engine, waits = _engine(transport)
    assert engine.extract_page(_page(), PageHints()).markdown == "ok"
    assert sum(waits) == pytest.approx(2.0 + 4.0)


def test_retry_after_header_sets_the_wait():
    transport = _ScriptedTransport(RemoteRateLimitError("429", 5.0), RemoteText("ok"))
    engine, waits = _engine(transport)
    engine.extract_page(_page(), PageHints())
    assert sum(waits) == pytest.approx(5.0)


def test_retries_stop_at_the_provider_limit():
    limit = get_provider("openai-compatible").limits.max_retries
    transport = _ScriptedTransport(*[RemoteServerError("500")] * (limit + 3))
    engine, _ = _engine(transport)
    with pytest.raises(RemoteServerError):
        engine.extract_page(_page(), PageHints())
    assert len(transport.prompts) == limit + 1


def test_wait_longer_than_the_cap_fails_the_page_instead_of_stalling_the_run():
    transport = _ScriptedTransport(
        RemoteRateLimitError("429", engine_mod.MAX_RETRY_WAIT_S + 1), RemoteText("ok")
    )
    engine, waits = _engine(transport)
    with pytest.raises(RemoteRateLimitError):
        engine.extract_page(_page(), PageHints())
    assert waits == []


@pytest.mark.parametrize(
    "error", [RemoteAuthError("401"), RemoteBadRequestError("400"), RemoteRefusalError("no")]
)
def test_permanent_failures_are_not_retried(error):
    transport = _ScriptedTransport(error, RemoteText("never reached"))
    engine, _ = _engine(transport)
    with pytest.raises(type(error)):
        engine.extract_page(_page(), PageHints())
    assert len(transport.prompts) == 1


def test_cancel_during_a_backoff_wait_stops_the_retry():
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        if calls["n"] > 2:
            raise JobCancelled()

    transport = _ScriptedTransport(RemoteRateLimitError("429", 30.0), RemoteText("ok"))
    engine, _ = _engine(transport, cancel=cancel)
    with pytest.raises(JobCancelled):
        engine.extract_page(_page(), PageHints())
    assert len(transport.prompts) == 1


def test_page_image_over_the_provider_limit_is_not_sent():
    provider = _with_limits(max_image_bytes=10)
    transport = _ScriptedTransport(RemoteText("never"))
    engine = RemoteEngine(provider, "example.com", transport, _no_cancel)
    with pytest.raises(RemoteBadRequestError, match="byte limit"):
        engine.extract_page(_page(), PageHints())
    assert transport.prompts == []


# -- keys -------------------------------------------------------------------


def test_key_never_appears_in_a_selection_repr():
    selection = _selection("anthropic", "https://api.anthropic.com")
    assert API_KEY not in repr(selection) and API_KEY not in repr(ExtractOptions(remote=selection))


def test_stored_key_is_bound_to_the_origin_it_was_entered_for():
    store = MemorySecretStore()
    store.set(key_account("home-server", "https://a.example.com"), API_KEY)
    assert store.get(key_account("home-server", "https://a.example.com")) == API_KEY
    assert store.get(key_account("home-server", "https://evil.example.net")) is None
    store.delete(key_account("home-server", "https://a.example.com"))
    assert store.get(key_account("home-server", "https://a.example.com")) is None
    assert not store.persistent


# -- the pipeline -----------------------------------------------------------


@pytest.fixture
def scanned_project(scanned_pdf, tmp_path):
    db = SidecarDB(tmp_path / "scan.ocrproj")
    db.initialize(sha256_of_file(scanned_pdf), "scan.pdf", 3)
    run_triage(scanned_pdf, db, JobControl(), NullReporter())
    yield scanned_pdf, db
    db.close()


def _run(pdf, db, selection, pages=(0,)):
    opts = ExtractOptions(page_indices=list(pages), remote=selection)
    return extract_document(pdf, db, opts, JobControl(), NullReporter())


def test_run_without_recorded_consent_sends_nothing(stub, scanned_project):
    pdf, db = scanned_project
    selection = _selection("openai-compatible", stub.base_url + "/v1")
    with pytest.raises(EgressNotConsentedError):
        _run(pdf, db, selection)
    assert stub.requests == []
    assert db.get_page(0).extracted_text is None


def test_consent_for_another_host_does_not_cover_this_one(stub, scanned_project):
    pdf, db = scanned_project
    selection = _selection("openai-compatible", stub.base_url + "/v1")
    db.grant_egress_consent("openai-compatible", "127.0.0.1:1", "test-model")
    with pytest.raises(EgressNotConsentedError):
        _run(pdf, db, selection)
    assert stub.requests == []


def test_consented_run_records_text_provider_host_and_model(stub, scanned_project, caplog):
    pdf, db = scanned_project
    selection = _selection("openai-compatible", stub.base_url + "/v1")
    host = selection.validated_url().host
    db.grant_egress_consent("openai-compatible", host, "test-model")
    stub.reply(200, _completion(PAGE_TEXT, finish="length"))
    with caplog.at_level(logging.DEBUG):
        stats = _run(pdf, db, selection)
    page = db.get_page(0)
    assert stats.pages_done == 1
    assert page.extracted_text == PAGE_TEXT
    assert page.engine_used == f"remote:openai-compatible@{host}"
    assert page.model_id == "served-model"
    assert "truncated" in {flag.kind for flag in db.flags_for_page(0)}
    assert API_KEY not in caplog.text and PAGE_TEXT not in caplog.text


def test_rejected_key_stops_the_run_after_one_request(stub, scanned_project):
    pdf, db = scanned_project
    selection = _selection("openai-compatible", stub.base_url + "/v1")
    db.grant_egress_consent("openai-compatible", selection.validated_url().host, "test-model")
    stub.reply(401, {"error": {"type": "invalid_api_key"}})
    with pytest.raises(RemoteAuthError):
        _run(pdf, db, selection, pages=(0, 1, 2))
    assert len(stub.requests) == 1


def test_born_digital_pages_never_leave_and_need_no_consent(stub, born_digital_pdf, tmp_path):
    with SidecarDB(tmp_path / "born.ocrproj") as db:
        db.initialize(sha256_of_file(born_digital_pdf), "born.pdf", 6)
        run_triage(born_digital_pdf, db, JobControl(), NullReporter())
        selection = _selection("openai-compatible", stub.base_url + "/v1")
        stats = extract_document(
            born_digital_pdf, db, ExtractOptions(remote=selection), JobControl(), NullReporter()
        )
        assert stats.pages_done == 6
        assert db.get_page(0).engine_used == "text_layer"
    assert stub.requests == []


def test_disallowed_base_url_is_refused_before_any_request(scanned_project):
    from rewriteocr.engines.remote.urlpolicy import UrlPolicyError

    pdf, db = scanned_project
    selection = _selection("openai-compatible", "http://api.example.com/v1")
    with pytest.raises(UrlPolicyError):
        _run(pdf, db, selection)
