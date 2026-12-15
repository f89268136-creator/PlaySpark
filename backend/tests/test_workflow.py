from io import BytesIO

from PIL import Image
import pytest

from app.agents.inspect import Inspection


def png(color):
    output = BytesIO()
    Image.new("RGB", (32, 20), color).save(output, "PNG")
    return output.getvalue()


OPENING = png("#124faa")
LATER = png("#e33778")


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
    def __init__(self, allowed=True, blockers=None):
        self.allowed = allowed
        self.blockers = list(blockers or [])
        self.calls = []
        self.audio_events = None
        self.tested_keys = None
        self.development_issues = []
        self.previous_scripts = []
        self.input_images = []
        self.development_assets = []

    def ask(self, role, schema, payload, images=()):
        self.calls.append(role)
        if role == "input_review":
            self.input_images = list(images)
        if role == "development":
            self.development_issues.append(payload["issue"])
            self.previous_scripts.append(payload.get("previousScript"))
            self.development_assets = payload["assets"]
        if role == "quality_review":
            self.audio_events = payload.get("audioEvents")
            self.tested_keys = payload.get("testedKeys")
            return schema.model_validate({
                "blocker": self.blockers.pop(0) if self.blockers else None,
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


BROKEN_SCENE = {
    "kind": "scene_transition", "target": "development", "observedIn": "later_frame",
    "evidence": "After Enter, the initial menu is gone and the entire play area is blank.",
}


@pytest.mark.parametrize(("blocking_attempts", "status", "rounds"), [
    (0, "succeeded", 0), (1, "succeeded", 1), (3, "failed", 2),
])
def test_quality_rework_limits_and_optional_nodes(blocking_attempts, status, rounds):
    from app.agents.workflow import run_workflow

    model = ModelStub(blockers=[BROKEN_SCENE] * blocking_attempts)
    events = []
    sample = Inspection([OPENING, LATER], [], [{"file": "sound.wav"}], ["Enter"])
    result = run_workflow("A silent maze with no animation", [], model,
                          lambda files, keys: sample,
                          lambda stage, outcome, message, **kw: events.append((stage, outcome, message, kw)))
    assert result["status"] == status
    assert result.get("round", 0) == rounds
    skipped = {stage for stage, outcome, _, _fields in events if outcome == "skipped"}
    assert skipped == {"music", "sound_effects", "animation"}
    assert model.calls.count("development") == rounds + 1
    assert model.audio_events == sample.audio_events
    assert model.tested_keys == ["Enter"]
    failed_reviews = [event for event in events if event[:2] == ("quality_review", "failed")]
    assert len(failed_reviews) == blocking_attempts
    for _, _, message, fields in failed_reviews:
        assert "场景切换" in message and "操作后画面" in message
        assert BROKEN_SCENE["evidence"] not in message
        assert fields["error_code"] == "QUALITY_SCENE_TRANSITION"
    if rounds:
        assert BROKEN_SCENE["evidence"] in model.development_issues[-1]
        assert "fillRect" in model.previous_scripts[-1]
    if status == "failed":
        assert "场景切换" in result["error_message"]


@pytest.mark.parametrize(("blocker", "sample", "expected_rounds"), [
    ({**BROKEN_SCENE, "evidence": " "}, Inspection([OPENING, LATER], [], [], ["Enter"]), 0),
    (BROKEN_SCENE, Inspection([OPENING, LATER], [], []), 0),
    ({**BROKEN_SCENE, "observedIn": "audio_events"}, Inspection([OPENING, LATER], [], []), 0),
    ({**BROKEN_SCENE, "kind": "missing_requirement", "requirementQuote": "Include a timer"},
     Inspection([OPENING, LATER], [], [], ["Enter"]), 0),
    ({**BROKEN_SCENE, "kind": "missing_requirement", "requirementQuote": "Use arrow keys",
      "evidence": "The on-screen controls ask the player to use W, A, S and D."},
     Inspection([OPENING, LATER], [], [], ["ArrowLeft"]), 1),
    ({**BROKEN_SCENE, "kind": "severe_audio", "observedIn": "audio_events",
      "evidence": "A clip repeatedly starts and stops immediately during this interaction."},
     Inspection([OPENING, LATER], [], []), 0),
    ({**BROKEN_SCENE, "kind": "prohibited_content", "observedIn": "opening_frame",
      "evidence": "The opening canvas displays a prohibited symbol."},
     Inspection([OPENING], [], []), 1),
])
def test_quality_blocks_only_with_observed_evidence(blocker, sample, expected_rounds):
    from app.agents.workflow import run_workflow

    model = ModelStub(blockers=[blocker])
    result = run_workflow("A maze. Use arrow keys.", [], model, lambda *_: sample, lambda *_, **kw: None)
    assert result["status"] == "succeeded"
    assert result["round"] == expected_rounds


def test_input_rejection_never_generates():
    from app.agents.workflow import run_workflow

    model = ModelStub(allowed=False)
    result = run_workflow("Review this input", [], model, None, lambda *args, **kwargs: None)
    assert result["status"] == "rejected"
    assert model.calls == ["input_review"]


@pytest.mark.parametrize("custom", [False, True])
def test_cover_uses_creator_selection_or_opening_frame_of_passed_candidate(custom):
    from app.agents.workflow import run_workflow

    model = ModelStub(blockers=[BROKEN_SCENE])
    reference = png("#a1bcde")
    chosen = png("#f3a829") if custom else None
    attempts = iter([
        Inspection([LATER, LATER], [], [], ["Enter"]),
        Inspection([OPENING, LATER], [], [], ["Enter"]),
    ])
    result = run_workflow("A maze", [reference], model, lambda *_: next(attempts),
                          lambda *_, **kwargs: None, cover_image=chosen)
    assert result["status"] == "succeeded" and result["round"] == 1
    expected_inputs = [reference, chosen] if custom else [reference]
    assert model.input_images == expected_inputs
    assert model.development_assets == ["assets/reference-1.png"]
    assert result["cover_path"] == ("assets/custom-cover.webp" if custom else "assets/opening-cover.webp")
    assert b"Press Enter" in result["files"]["opening.html"]
    assert b"Press Enter" in result["files"]["play.html"]
    with Image.open(BytesIO(result["files"][result["cover_path"]])) as image:
        assert image.format == "WEBP"
        assert image.getpixel((0, 0)) == ((243, 168, 41) if custom else (18, 79, 170))


def test_custom_cover_must_pass_input_review():
    from app.agents.workflow import run_workflow

    model = ModelStub(allowed=False)
    result = run_workflow("A maze", [], model, None, lambda *_, **kwargs: None, cover_image=OPENING)

    assert model.input_images == [OPENING]
    assert result["error_code"] == "CONTENT_POLICY_VIOLATION"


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
                          lambda files, keys: Inspection([OPENING], [], []),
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
                          lambda files, keys: Inspection([OPENING], next(attempts), []),
                          lambda *args, **kwargs: None)
    assert result["status"] == "succeeded"
    assert result["round"] == 1
    assert model.calls.count("quality_review") == 1
    assert "JavaScript runtime error" in model.development_issues[-1]
