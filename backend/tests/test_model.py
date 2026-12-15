from contextlib import contextmanager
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
