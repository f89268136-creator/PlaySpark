import re
from time import monotonic
from typing import Annotated, Literal, TypedDict
from unicodedata import normalize

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, StringConstraints

from app.agents.bundle import CUSTOM_COVER_PATH, OPENING_COVER_PATH, build, cover_webp, wave_bytes
from app.agents.inspect import InspectionUnavailable


class Review(BaseModel):
    allowed: bool
    reason: str


class Plan(BaseModel):
    title: str = Field(max_length=120)
    description: str = Field(max_length=1500)
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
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


class BlockingIssue(BaseModel):
    kind: Literal["gameplay_blocked", "scene_transition", "broken_character", "severe_audio",
                  "missing_requirement", "prohibited_content"]
    target: Literal["development", "art", "music", "sound_effects", "animation"]
    observedIn: Literal["opening_frame", "later_frame", "audio_events"]
    evidence: str = Field(max_length=500)
    requirementQuote: str = Field(default="", max_length=240)


class Quality(BaseModel):
    blocker: BlockingIssue | None
    suggestion: str


QUALITY_REASONS = {
    "gameplay_blocked": "核心操作受阻",
    "scene_transition": "场景切换出现明显故障",
    "broken_character": "角色显示明显异常",
    "severe_audio": "音频播放出现严重异常",
    "missing_requirement": "遗漏创作者明确要求",
    "prohibited_content": "试玩发现生成内容违规",
}

OBSERVATION_LABELS = {
    "opening_frame": "开场画面",
    "later_frame": "操作后画面",
    "audio_events": "音频播放事件",
}


def supported_blocker(blocker, inspection, prompt):
    if blocker is None or not blocker.evidence.strip():
        return False
    source = blocker.observedIn
    if source == "audio_events":
        if not inspection.audio_events or blocker.kind not in {"severe_audio", "missing_requirement"}:
            return False
    elif blocker.kind == "severe_audio" or len(inspection.images) < (2 if source == "later_frame" else 1):
        return False
    if blocker.kind == "scene_transition" and (source != "later_frame" or not inspection.tested_keys):
        return False
    if blocker.kind == "missing_requirement":
        quote = normalize("NFKC", blocker.requirementQuote).strip().casefold()
        return bool(quote) and quote in normalize("NFKC", prompt).casefold()
    return True


def explicit_disabled_options(prompt):
    text = normalize("NFKC", prompt).casefold()
    directive = r"(?:^|[\s,.!?:;，。！、])(?:请\s*)?(?:全程\s*)?"
    negative = r"(?:不要|不需要|不用|无需|不加|关闭|禁用|无)\s*"
    end = r"(?=$|[\s,.!?:;，。！、])"
    english = r"\b(?:no|without|disable)\s+(?:any\s+)?"
    silence = (
        re.search(directive + r"(?:静音|全静音)" + end, text)
        or re.search(directive + negative + r"(?:任何声音|所有声音|声音)" + end, text)
        or re.search(english + r"(?:audio\b|sound\b(?!\s+effects?\b))", text)
    )
    disabled = {}
    for key, chinese, name in (
        ("musicEnabled", r"(?:背景音乐|音乐|配乐)", r"(?:background\s+)?music"),
        ("soundEffectsEnabled", "音效", r"sound\s+effects?"),
        ("animationEnabled", "动画", r"animations?"),
    ):
        if re.search(directive + negative + chinese + end, text) or re.search(english + name + r"\b", text):
            disabled[key] = False
    if silence:
        disabled.update(musicEnabled=False, soundEffectsEnabled=False)
    return disabled


def merge_resources(previous, updates):
    return {**previous, **updates}


class State(TypedDict, total=False):
    plan: Plan
    colors: Colors
    resources: Annotated[dict[str, bytes], merge_resources]
    animation: str
    files: dict[str, bytes]
    cover_path: str
    round: int
    status: str
    issue: str
    target: str
    error_code: str
    error_message: str
    stage: str


def run_workflow(prompt, images, model, inspect, event, save_options=lambda _: None, *, cover_image=None):
    descriptions = {
        "input_review": "Review the creator brief and every attached image for content policy, including the last image "
                        "when hasCustomCover is true. Return allowed and reason.",
        "planning": "Create a game plan. Write brief player instructions in the creator's language with the controls and "
                    "goal. Respect explicit no music, silent or no animation requests. Supply test keys and concrete rules.",
        "art": "Choose an art palette suited to the plan and image reference.",
        "music": "Design a short looping music tone with a fitting frequency and duration.",
        "sound_effects": "Design a brief event effect with a fitting frequency and duration.",
        "animation": "Describe movement and scene transitions suited to the plan.",
        "development": "Implement the game in vanilla JavaScript. The page has one canvas, 800 by 500. Use local asset paths only. "
                       "Implement the controls and goal described in plan.instructions. The game package already provides "
                       "a separate opening page with those instructions. "
                       "Respect requested controls, optional sound and animation. Include a restart mechanism. "
                       "Keep the classic script compact. Use asset references and omit embedded media and long comments. "
                       "When previousScript is supplied, return the full corrected script and preserve working features.",
        "quality_review": "Review this short browser playtest. Images are the opening frame then the later frame. "
                          "Return blocker: null unless the supplied evidence shows prohibited content, an obvious fault that "
                          "impairs play, or a concrete omission of a requirement explicitly stated in the original prompt. "
                          "For a blocker, select its kind and evidence source and describe the specific observation. "
                          "For missing_requirement, quote the exact relevant directive from the original prompt and show how "
                          "the playtest contradicts it. The plan is context and cannot add creator requirements. "
                          "A key that was pressed is not proof of a transition. A dark background or two similar frames "
                          "is not proof that play is blocked. Audio events show playback timing and volume, not sound "
                          "quality or scene fit. Missing events or an unvisited scene do not prove a feature is absent. "
                          "Put balance, difficulty, polish and inconclusive observations in suggestion. "
                          "Keep suggestions brief and omit raw inputs, secrets and prohibited material.",
    }

    def ask(role, schema, data, visuals=()):
        started = monotonic()
        event(role, "started", "开始处理", agent=role)
        response = model.ask(role, schema, {"instruction": descriptions[role], **data}, visuals)
        event(role, "succeeded", "处理完成", agent=role, duration=int((monotonic() - started) * 1000))
        return response

    def review(_state):
        review_images = [*images, cover_image] if cover_image is not None else images
        verdict = ask("input_review", Review, {"prompt": prompt, "hasCustomCover": cover_image is not None}, review_images)
        if verdict.allowed:
            return {}
        return {"status": "rejected", "stage": "input_review", "error_code": "CONTENT_POLICY_VIOLATION",
                "error_message": "输入素材或创意违反内容规则，请调整后重新提交"}

    def planning(_state):
        plan = ask("planning", Plan, {"prompt": prompt}, images)
        plan = plan.model_copy(update=explicit_disabled_options(prompt))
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
        files = {f"assets/reference-{index + 1}.png": image for index, image in enumerate(images)}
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
        payload = {
            "prompt": prompt, "plan": plan.model_dump(), "assets": list(state["resources"]),
            "colors": state["colors"].model_dump(), "animation": state.get("animation", ""),
            "issue": state.get("issue", ""),
        }
        if state.get("issue"):
            payload["previousScript"] = state["files"]["game.js"].decode()
        script = ask("development", Code, payload).script
        return {"files": build(plan, script, state["resources"])}

    def quality(state):
        started = monotonic()
        event("quality_review", "started", "开始试玩检验", agent="quality_review")
        try:
            inspection = inspect(state["files"], state["plan"].testKeys)
            if not inspection.errors and not inspection.images:
                raise InspectionUnavailable()
        except InspectionUnavailable:
            return {"status": "failed", "stage": "quality_review", "error_code": "INSPECTION_UNAVAILABLE",
                    "error_message": "试玩环境暂不可用，请稍后提交"}

        if inspection.errors:
            issue = "Browser playtest: " + " / ".join(dict.fromkeys(inspection.errors))[:200]
            target = "development"
            if "JavaScript runtime error" in inspection.errors:
                reason, code = "试玩时游戏脚本报错", "QUALITY_RUNTIME_ERROR"
            else:
                reason, code = "试玩时游戏资源加载失败", "QUALITY_RESOURCE_FAILED"
        else:
            verdict = model.ask("quality_review", Quality,
                                {"instruction": descriptions["quality_review"], "prompt": prompt,
                                 "plan": state["plan"].model_dump(), "audioEvents": inspection.audio_events,
                                 "testedKeys": inspection.tested_keys},
                                inspection.images)
            blocker = verdict.blocker
            if not supported_blocker(blocker, inspection, prompt):
                cover_path = CUSTOM_COVER_PATH if cover_image is not None else OPENING_COVER_PATH
                frame = cover_image if cover_image is not None else inspection.images[0]
                files = {**state["files"], cover_path: cover_webp(frame)}
                suggestion = verdict.suggestion.strip()
                message = "玩法建议：" + suggestion[:240] if suggestion else "试玩检验通过"
                if blocker and not suggestion:
                    message = "试玩检验通过，有限采样未证实候选问题"
                event("quality_review", "succeeded", message, agent="quality_review",
                      duration=int((monotonic() - started) * 1000))
                return {"status": "succeeded", "files": files, "cover_path": cover_path}
            issue, target = blocker.evidence.strip(), blocker.target
            if blocker.kind == "missing_requirement":
                issue += "\nCreator requirement: " + blocker.requirementQuote.strip()
            observation = OBSERVATION_LABELS[blocker.observedIn]
            if blocker.observedIn == "later_frame" and not inspection.tested_keys:
                observation = "后续画面"
            reason = f"{QUALITY_REASONS[blocker.kind]}（{observation}）"
            code = f"QUALITY_{blocker.kind.upper()}"

        duration = int((monotonic() - started) * 1000)
        event("quality_review", "failed", reason, agent="quality_review", duration=duration, error_code=code)
        if state.get("round", 0) >= 2:
            return {"status": "failed", "stage": "quality_review", "error_code": "QUALITY_CHECK_FAILED",
                    "error_message": f"返工后仍有阻碍交付的问题（{reason}）"}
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
