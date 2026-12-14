from time import monotonic
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.bundle import build, cover, wave_bytes


class Review(BaseModel):
    allowed: bool
    reason: str


class Plan(BaseModel):
    title: str = Field(max_length=120)
    description: str = Field(max_length=1500)
    instructions: str = Field(max_length=1000)
    tags: list[str] = Field(max_length=8)
    musicEnabled: bool
    soundEffectsEnabled: bool
    animationEnabled: bool
    testKeys: list[str] = Field(max_length=5)
    rules: str = ""


class Colors(BaseModel):
    background: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    foreground: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class Sound(BaseModel):
    frequency: int = Field(ge=80, le=2000)
    duration: float = Field(ge=0.08, le=4)


class Animation(BaseModel):
    guidance: str = Field(max_length=2000)


class Code(BaseModel):
    script: str = Field(min_length=1, max_length=120_000)


class Quality(BaseModel):
    issue: str
    target: Literal["development", "art", "music", "sound_effects", "animation"]
    suggestion: str


def merge_resources(previous, updates):
    return {**previous, **updates}


class State(TypedDict, total=False):
    plan: Plan
    colors: Colors
    resources: Annotated[dict[str, bytes], merge_resources]
    animation: str
    files: dict[str, bytes]
    round: int
    status: str
    issue: str
    target: str
    error_code: str
    error_message: str
    stage: str


def run_workflow(prompt, images, model, inspect, event, save_options=lambda _: None):
    descriptions = {
        "input_review": "Review the creator brief and attachments for content policy. Return allowed and reason.",
        "planning": "Create a game plan. Respect explicit no music, silent or no animation requests. Supply test keys and concrete rules.",
        "art": "Choose an art palette suited to the plan and image reference.",
        "music": "Design a short looping music tone with a fitting frequency and duration.",
        "sound_effects": "Design a brief event effect with a fitting frequency and duration.",
        "animation": "Describe movement and scene transitions suited to the plan.",
        "development": "Implement the game in vanilla JavaScript. The page has one canvas, 800 by 500. Use local asset paths only. "
                       "Respect requested controls, optional sound and animation. Include a restart mechanism. Output a classic script.",
        "quality_review": "Inspect screenshots, playback timings and creator requirements. Return an issue only for obvious "
                          "visual or sound faults, a missing explicit requirement or prohibited output. Give balance and polish "
                          "suggestions separately. Do not assume unheard audio or unvisited scenes were verified.",
    }

    def ask(role, schema, data, visuals=()):
        started = monotonic()
        event(role, "started", "开始处理", agent=role)
        response = model.ask(role, schema, {"instruction": descriptions[role], **data}, visuals)
        event(role, "succeeded", "处理完成", agent=role, duration=int((monotonic() - started) * 1000))
        return response

    def review(_state):
        verdict = ask("input_review", Review, {"prompt": prompt}, images)
        if verdict.allowed:
            return {}
        return {"status": "rejected", "stage": "input_review", "error_code": "CONTENT_POLICY_VIOLATION",
                "error_message": "输入素材或创意违反内容规则，请调整后重新提交"}

    def planning(_state):
        plan = ask("planning", Plan, {"prompt": prompt}, images)
        save_options(plan.model_dump(include={"musicEnabled", "soundEffectsEnabled", "animationEnabled"}))
        for role, enabled in optional_roles(plan):
            if not enabled:
                event(role, "skipped", "按创作要求跳过", agent=role)
        return {"plan": plan}

    def optional_roles(plan):
        return [("music", plan.musicEnabled), ("sound_effects", plan.soundEffectsEnabled),
                ("animation", plan.animationEnabled)]

    def asset_context(state):
        return {"plan": state["plan"].model_dump(), "issue": state.get("issue", "")}

    def art(state):
        colors = ask("art", Colors, asset_context(state), images)
        files = {"assets/cover.webp": cover(colors, images[0] if images else None)}
        files.update({f"assets/reference-{index + 1}.png": image for index, image in enumerate(images)})
        return {"colors": colors, "resources": files}

    def audio(role):
        def create_sound(state):
            sound = ask(role, Sound, asset_context(state))
            return {"resources": {f"assets/{role}.wav": wave_bytes(sound.frequency, sound.duration)}}
        return create_sound

    def animation(state):
        return {"animation": ask("animation", Animation, asset_context(state)).guidance}

    def development(state):
        plan = state["plan"]
        script = ask("development", Code, {
            "prompt": prompt, "plan": plan.model_dump(), "assets": list(state["resources"]),
            "colors": state["colors"].model_dump(), "animation": state.get("animation", ""),
            "issue": state.get("issue", ""),
        }).script
        return {"files": build(plan, script, state["resources"])}

    def quality(state):
        inspection = inspect(state["files"], state["plan"].testKeys)
        verdict = ask("quality_review", Quality,
                      {"prompt": prompt, "plan": state["plan"].model_dump(), "errors": inspection.errors,
                       "audioEvents": inspection.audio_events},
                      inspection.images)
        issue = "试玩时游戏无法正常运行" if inspection.errors else verdict.issue.strip()
        if not issue:
            if verdict.suggestion:
                event("quality_review", "succeeded", "玩法建议：" + verdict.suggestion[:240])
            return {"status": "succeeded"}
        if state.get("round", 0) >= 2:
            return {"status": "failed", "stage": "quality_review", "error_code": "QUALITY_CHECK_FAILED",
                    "error_message": "返工后仍有阻碍交付的问题"}
        target = "development" if inspection.errors else verdict.target
        event("rework", "started", "试玩发现明显问题，重新生成对应部分", advance_round=True)
        return {"round": state.get("round", 0) + 1, "issue": issue, "target": target}

    graph = StateGraph(State)
    for name, function in (("review", review), ("planning", planning), ("art", art), ("music", audio("music")),
                           ("sound_effects", audio("sound_effects")), ("animation", animation),
                           ("development", development), ("quality", quality)):
        graph.add_node(name, function)
    graph.add_edge(START, "review")
    graph.add_conditional_edges("review", lambda state: END if state.get("status") == "rejected" else "planning")
    graph.add_conditional_edges("planning", lambda state: [
        "art", *(role for role, enabled in optional_roles(state["plan"]) if enabled)
    ])
    for node in ("art", "music", "sound_effects", "animation"):
        graph.add_edge(node, "development")
    graph.add_edge("development", "quality")

    def after_quality(state):
        if state.get("status"):
            return END
        target = state.get("target")
        if target == "art" or dict(optional_roles(state["plan"])).get(target):
            return target
        return "development"

    graph.add_conditional_edges("quality", after_quality)
    return graph.compile().invoke({"round": 0})
