from types import SimpleNamespace

import pytest


class ModelStub:
    def __init__(self, allowed=True, issues=None):
        self.allowed = allowed
        self.issues = list(issues or [])
        self.calls = []
        self.audio_events = None

    def ask(self, role, schema, payload, images=()):
        self.calls.append(role)
        if role == "quality_review":
            self.audio_events = payload.get("audioEvents")
            return schema.model_validate({
                "issue": self.issues.pop(0) if self.issues else "", "target": "development",
                "suggestion": "Adjust difficulty later",
            })
        responses = {
            "input_review": {"allowed": self.allowed, "reason": "input refused"},
            "planning": {"title": "Neon Maze", "description": "Find the exit", "instructions": "Press Enter",
                         "tags": ["Puzzle"], "musicEnabled": False, "soundEffectsEnabled": False,
                         "animationEnabled": False, "testKeys": ["Enter"]},
            "art": {"background": "#142a4f", "foreground": "#f8c370", "accent": "#53e5b3"},
            "development": {"script": "document.querySelector('canvas').getContext('2d').fillRect(0,0,10,10);"},
        }
        return schema.model_validate(responses[role])


@pytest.mark.parametrize(("issues", "status", "rounds"), [([], "succeeded", 0),
    (["Black screen"], "succeeded", 1), (["Black screen"] * 3, "failed", 2)])
def test_quality_rework_limits_and_optional_nodes(issues, status, rounds):
    from app.agents.workflow import run_workflow

    model = ModelStub(issues=issues)
    events = []
    result = run_workflow("A silent maze with no animation", [], model,
                          lambda files, keys: SimpleNamespace(images=[], errors=[], audio_events=[{"file": "sound.wav"}]),
                          lambda stage, outcome, message, **kwargs: events.append((stage, outcome)))
    assert result["status"] == status
    assert result.get("round", 0) == rounds
    assert all((stage, "skipped") in events for stage in ("music", "sound_effects", "animation"))
    assert model.calls.count("development") == rounds + 1
    assert model.audio_events == [{"file": "sound.wav"}]


def test_input_rejection_never_generates():
    from app.agents.workflow import run_workflow

    model = ModelStub(allowed=False)
    result = run_workflow("Review this input", [], model, None, lambda *args, **kwargs: None)
    assert result["status"] == "rejected"
    assert model.calls == ["input_review"]
