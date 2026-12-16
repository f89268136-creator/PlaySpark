from contextlib import contextmanager
from decimal import Decimal
import json

import httpx
import pytest

from app.agents.model import Model, ModelUnavailable
from app.agents.workflow import Code, Review
from app.core.config import Settings


@pytest.mark.parametrize(("wire_api", "endpoint"), [
    ("chat_completions", "/chat/completions"), ("responses", "/responses"),
])
def test_model_sends_multimodal_structured_request(monkeypatch, wire_api, endpoint):
    answer = '{"allowed":true,"reason":"accepted"}'

    def post(url, json, headers, timeout):
        assert url == "https://models.example.com/v1" + endpoint
        assert headers["Authorization"] == "Bearer unit-test-only"
        assert json["model"] == "gpt-6.2-sol"
        if wire_api == "responses":
            assert json["text"]["format"] == {"type": "json_object"}
            assert "Return only JSON" in json["instructions"]
            content = json["input"][0]["content"]
            assert content[0]["type"] == "input_text"
            assert content[1] == {
                "type": "input_image", "image_url": "data:image/png;base64,cG5n", "detail": "auto",
            }
            body = {
                "status": "completed",
                "output": [
                    {"type": "reasoning", "summary": []},
                    {"type": "message", "content": [{"type": "output_text", "text": answer}]},
                ],
            }
        else:
            assert json["response_format"] == {"type": "json_object"}
            content = json["messages"][1]["content"]
            assert content[1]["image_url"]["url"] == "data:image/png;base64,cG5n"
            body = {"choices": [{"message": {"content": answer}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    model = Model(Settings(model_base_url="https://models.example.com/v1/", model_name="gpt-6.2-sol",
                           model_api_key="unit-test-only", model_wire_api=wire_api))
    assert model.ask("input_review", Review, {"prompt": "A maze"}, [b"png"]).allowed


def test_incomplete_responses_are_rejected(monkeypatch):
    def post(url, **_kwargs):
        return httpx.Response(200, json={"status": "incomplete", "output": []},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="gpt-6.2-sol",
                           model_api_key="unit-test-only", model_wire_api="responses"))
    with pytest.raises(ModelUnavailable, match="Invalid structured"):
        model.ask("input_review", Review, {"prompt": "A maze"})


def test_development_has_more_time_than_other_roles(monkeypatch):
    timeouts = []

    def post(url, timeout, json, **_kwargs):
        timeouts.append(timeout)
        content = '{"script":"const ready = true;"}' if "Role: development" in json["messages"][0]["content"] else (
            '{"allowed":true,"reason":"accepted"}'
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="unit-test-only"))
    model.ask("development", Code, {"prompt": "A maze"})
    model.ask("input_review", Review, {"prompt": "A maze"})
    development, review = timeouts
    assert development.read > review.read
    assert development.connect == review.connect


@pytest.mark.parametrize(("failure", "expected_code", "attempts"), [
    ("timeout", "MODEL_TIMEOUT", 2),
    (401, "MODEL_AUTH_FAILED", 1),
    (429, "MODEL_RATE_LIMITED", 2),
])
def test_model_reports_the_failure_reason(monkeypatch, failure, expected_code, attempts):
    calls = []

    def post(url, **_kwargs):
        calls.append(url)
        request = httpx.Request("POST", url)
        if failure == "timeout":
            raise httpx.ReadTimeout("Test timeout", request=request)
        return httpx.Response(failure, request=request)

    monkeypatch.setattr(httpx, "post", post)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="unit-test-only"))
    with pytest.raises(ModelUnavailable) as caught:
        model.ask("development", Code, {"prompt": "A maze"})
    assert caught.value.code == expected_code
    assert len(calls) == attempts


def test_development_streams_thinking_and_only_parses_final_content(monkeypatch):
    request_bodies = []

    @contextmanager
    def stream(method, url, **kwargs):
        request_bodies.append(kwargs["json"])
        chunks = [
            {"delta": {"reasoning_content": "Reviewing edge cases"}},
            {"delta": {"content": '{"script":"const ready'}},
            {"delta": {"content": ' = true;"}'}, "finish_reason": "stop"},
        ]
        events = "".join("data: " + json.dumps({"choices": [chunk]}) + "\n\n" for chunk in chunks)
        yield httpx.Response(200, text=events + "data: [DONE]\n\n",
                             request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", stream)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="unit-test-only", model_development_stream=True))
    result = model.ask("development", Code, {"prompt": "A maze"})
    assert result.script == "const ready = true;"
    assert request_bodies[0]["stream"] is True


def test_truncated_stream_rejects_partially_generated_game(monkeypatch):
    @contextmanager
    def stream(method, url, **_kwargs):
        data = {"choices": [{"delta": {"content": '{"script":"short"}'}, "finish_reason": "length"}]}
        yield httpx.Response(200, text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n",
                             request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", stream)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="unit-test-only", model_development_stream=True))
    with pytest.raises(ModelUnavailable) as caught:
        model.ask("development", Code, {"prompt": "A maze"})
    assert caught.value.code == "MODEL_INVALID_RESPONSE"


def test_reports_every_attempt_and_prices_invalid_responses_with_usage(monkeypatch):
    reports = []
    responses = iter([503, 200])

    def post(url, **_kwargs):
        status = next(responses)
        return httpx.Response(status, request=httpx.Request("POST", url), json={
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "invalid JSON"}]}],
            "usage": {"input_tokens": 1_500, "output_tokens": 750},
        } if status == 200 else {})

    monkeypatch.setattr(httpx, "post", post)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="fixture", model_wire_api="responses",
                           model_input_price_per_million="2", model_output_price_per_million="8"),
                  on_usage=reports.append)
    with pytest.raises(ModelUnavailable, match="Invalid structured"):
        model.ask("input_review", Review, {"prompt": "A maze"})
    first, second = reports
    assert (first.input_tokens, first.output_tokens, first.estimated_cost) == (None, None, None)
    assert (second.input_tokens, second.output_tokens, second.estimated_cost) == (1500, 750, Decimal("0.009"))
    assert second.currency == "CNY"


def test_stream_records_the_usage_chunk_after_finish(monkeypatch):
    reports = []

    @contextmanager
    def stream(method, url, **kwargs):
        assert kwargs["json"]["stream_options"] == {"include_usage": True}
        events = [
            {"choices": [{"delta": {"content": '{"script":"const ready = true;"}'}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 82, "completion_tokens": 16}},
        ]
        body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        yield httpx.Response(200, text=body + "data: [DONE]\n\n", request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", stream)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="fixture", model_development_stream=True), on_usage=reports.append)
    assert model.ask("development", Code, {}).script == "const ready = true;"
    assert (reports[0].input_tokens, reports[0].output_tokens, reports[0].estimated_cost) == (82, 16, None)


def test_stream_retries_without_usage_option_when_provider_rejects_it(monkeypatch):
    reports = []
    request_options = []

    @contextmanager
    def stream(method, url, **kwargs):
        options = kwargs["json"].get("stream_options")
        request_options.append(options)
        request = httpx.Request(method, url)
        if options:
            yield httpx.Response(400, json={"error": {"param": "stream_options"}}, request=request)
        else:
            chunk = {"choices": [{"delta": {"content": '{"script":"const ready = true;"}'}, "finish_reason": "stop"}]}
            yield httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\n", request=request)

    monkeypatch.setattr(httpx, "stream", stream)
    model = Model(Settings(model_base_url="https://models.example.com/v1", model_name="test-model",
                           model_api_key="fixture", model_development_stream=True), on_usage=reports.append)
    assert model.ask("development", Code, {}).script == "const ready = true;"
    assert request_options == [{"include_usage": True}, None]
    assert len(reports) == 2 and all(item.input_tokens is None for item in reports)
