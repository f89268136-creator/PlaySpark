from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(("prompt", "expected"), [
    ("A game without sound effects", {"soundEffectsEnabled": False}),
    ("No background music, no animations", {"musicEnabled": False, "animationEnabled": False}),
    ("请全程静音。", {"musicEnabled": False, "soundEffectsEnabled": False}),
    ("需要一个关闭音效按钮。", {}),
])
def test_explicit_disabled_options_do_not_infer_unrelated_features(prompt, expected):
    from app.agents.workflow import explicit_disabled_options

    assert explicit_disabled_options(prompt) == expected


class ModelStub:
    def __init__(self, allowed=True, issues=None):
        self.allowed = allowed
        self.issues = list(issues or [])
        self.calls = []
        self.audio_events = None
        self.development_issues = []

    def ask(self, role, schema, payload, images=()):
        self.calls.append(role)
        if role == "development":
            self.development_issues.append(payload["issue"])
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
            "sound_effects": {"frequency": 440, "duration": 0.12},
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


def test_explicit_creator_options_override_inconsistent_plan():
    from app.agents.workflow import run_workflow

    class ConflictingPlan(ModelStub):
        def ask(self, role, schema, payload, images=()):
            response = super().ask(role, schema, payload, images)
            if role == "planning":
                return response.model_copy(update={
                    "musicEnabled": True, "animationEnabled": True, "soundEffectsEnabled": True,
                })
            return response

    model = ConflictingPlan()
    result = run_workflow("做一个迷宫，请不要配乐，保留音效，不需要动画。", [], model,
                          lambda files, keys: SimpleNamespace(images=[], errors=[], audio_events=[]),
                          lambda *args, **kwargs: None)
    assert result["status"] == "succeeded"
    assert "music" not in model.calls
    assert "animation" not in model.calls
    assert "sound_effects" in model.calls
    assert "assets/sound_effects.wav" in result["files"]


def test_browser_unavailable_does_not_consume_rework_rounds():
    from app.agents.inspect import InspectionUnavailable
    from app.agents.workflow import run_workflow

    def unavailable(*_args):
        raise InspectionUnavailable()

    model = ModelStub()
    result = run_workflow("A maze", [], model, unavailable, lambda *args, **kwargs: None)
    assert result["status"] == "failed"
    assert result["error_code"] == "INSPECTION_UNAVAILABLE"
    assert result["round"] == 0
    assert model.calls.count("development") == 1
    assert "quality_review" not in model.calls


def test_cannot_launch_browser_reports_inspection_unavailable(tmp_path):
    from app.agents.inspect import InspectionUnavailable, inspect

    with pytest.raises(InspectionUnavailable):
        inspect({}, [], executable=str(tmp_path / "missing-browser"))


def test_runtime_error_reaches_developer_without_spending_quality_model_call():
    from app.agents.workflow import run_workflow

    attempts = iter([["JavaScript runtime error"], []])
    model = ModelStub()
    result = run_workflow("A maze", [], model,
                          lambda files, keys: SimpleNamespace(images=[], errors=next(attempts), audio_events=[]),
                          lambda *args, **kwargs: None)
    assert result["status"] == "succeeded"
    assert result["round"] == 1
    assert model.calls.count("quality_review") == 1
    assert "JavaScript runtime error" in model.development_issues[-1]
