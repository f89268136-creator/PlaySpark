from contextlib import ExitStack, contextmanager
from datetime import datetime, UTC
import json
import logging
from logging.handlers import RotatingFileHandler
import os


EVENT_LABELS = {
    ("web", "request"): "前端请求",
    ("api", "request"): "接口请求",
    ("api", "dependency"): "依赖服务异常",
    "job.step": "创作任务步骤",
    "play.resolve": "读取游戏清单",
    "play.browser": "浏览器游玩结果",
    "auth.oauth": "第三方登录回调",
    "resource": "游戏资源",
    "publication": "发布游戏",
    "game.unpublish": "下线游戏",
    "game.delete": "删除游戏",
    "seed": "导入内置游戏",
    "start": "Worker 启动",
    "model_failure": "模型调用失败",
    "model.usage": "模型调用用量",
    "failure": "创作执行异常",
    "loop": "Worker 循环异常",
    "lease": "任务租约失效",
    "lease_renewal": "任务续租失败",
}

STAGE_LABELS = {
    "queued": "排队", "input_review": "输入审核", "planning": "策划",
    "art": "美术", "music": "配乐", "sound_effects": "音效", "animation": "动画", "development": "开发",
    "quality_review": "试玩检验", "rework": "返工", "upload": "上传",
    "completed": "完成", "resolve": "读取游戏信息", "download": "下载", "initialize": "启动游戏",
}

LOGGER = logging.getLogger("playspark")


def _display(value):
    value = str(value)
    if not value.isprintable() or any(character.isspace() for character in value):
        return json.dumps(value, ensure_ascii=False)
    return value


class EventFormatter(logging.Formatter):
    def __init__(self, as_json=False):
        super().__init__()
        self.as_json = as_json

    def format(self, record):
        data = record.event_data
        if self.as_json:
            return json.dumps(dict(level=record.levelname, **data), ensure_ascii=False, default=str)
        time, service, event = (data[key] for key in ("time", "service", "event"))
        label = EVENT_LABELS.get((service, event), EVENT_LABELS.get(event, event))
        if data.get("stage") in STAGE_LABELS:
            label += f" · {STAGE_LABELS[data['stage']]}"
        details = " ".join(
            f"{key}={_display(value)}"
            for key, value in data.items() if key not in ("time", "service")
        )
        return f"{time} {record.levelname:<7} [{service}] {label} | {details}"


def log(service, event, **fields):
    payload = dict(
        time=datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        service=service, event=event,
        **{key: value for key, value in fields.items() if value is not None},
    )
    result = fields.get("result")
    level = logging.INFO
    if result in ("failed", "unavailable") or (isinstance(result, int) and result >= 500):
        level = logging.ERROR
    elif result in ("missing", "lost", "rejected", "invalid_manifest") or (isinstance(result, int) and result >= 400):
        level = logging.WARNING
    LOGGER.log(level, event, extra={"event_data": payload})


def _add_file_log(stack, path, frontend):
    handler = RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(EventFormatter())
    handler.addFilter(lambda record: (record.event_data["service"] in ("web", "browser")) == frontend)
    stack.callback(handler.close)
    LOGGER.addHandler(handler)
    stack.callback(LOGGER.removeHandler, handler)


@contextmanager
def configure_preview_logs(log_dir):
    log_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        _add_file_log(stack, log_dir / "frontend.log", frontend=True)
        _add_file_log(stack, log_dir / "backend.log", frontend=False)
        yield


LOGGER.setLevel(logging.INFO)
if not LOGGER.handlers:
    console = logging.StreamHandler()
    console.setFormatter(EventFormatter(as_json=os.getenv("PLAYSPARK_LOG_FORMAT", "text") == "json"))
    LOGGER.addHandler(console)
