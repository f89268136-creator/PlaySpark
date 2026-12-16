from datetime import timedelta
from functools import partial
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.agents.inspect import inspect
from app.agents.model import Model, ModelUnavailable
from app.agents.workflow import run_workflow
from app.core.config import Settings
from app.core.logging import log
from app.db.events import append_event, finish_job
from app.db.models import Asset, GameVersion, GenerationJob, JobAsset, ModelUsage, now
from app.db.session import Database
from app.runtime.manifest import pack
from app.storage.oss import ObjectStorage, StorageUnavailable


LEASE = timedelta(minutes=6)
LEASE_HEARTBEAT_SECONDS = 45
ASSET_STAGES = {"art", "music", "sound_effects", "animation"}
MODEL_FAILURE_MESSAGES = {
    "MODEL_AUTH_FAILED": "模型服务鉴权失败，请检查 API 密钥和地址",
    "MODEL_INVALID_RESPONSE": "模型返回格式不符合要求，请重试",
    "MODEL_NOT_CONFIGURED": "模型服务配置不完整",
    "MODEL_RATE_LIMITED": "模型服务请求过多，请稍后重试",
    "MODEL_REQUEST_REJECTED": "模型服务拒绝了请求，请检查模型和接口配置",
    "MODEL_TIMEOUT": "模型生成超时，请重试",
}


class LeaseLost(Exception):
    pass


def claim(database):
    with database.session.begin() as db:
        expired = db.scalars(select(GenerationJob).where(
            GenerationJob.status == "running", GenerationJob.lease_expires_at <= now()
        ).with_for_update(skip_locked=True)).all()
        for job in expired:
            finish_job(db, job, "failed", job.current_stage, "WORKER_TIMEOUT", "任务超时，请重新提交")
        job = db.scalar(select(GenerationJob).where(GenerationJob.status == "pending")
                        .order_by(GenerationJob.created_at, GenerationJob.id).limit(1)
                        .with_for_update(skip_locked=True))
        if job is None:
            return None
        job.lease_token, job.started_at = uuid4(), now()
        job.lease_expires_at = job.started_at + LEASE
        job.status = "running"
        job.current_stage = "input_review"
        return job.id, job.lease_token


def leased(db, job_id, token):
    job = db.scalar(select(GenerationJob).where(
        GenerationJob.id == job_id, GenerationJob.lease_token == token,
        GenerationJob.lease_expires_at > now(), GenerationJob.status == "running",
    ).with_for_update())
    if not job:
        raise LeaseLost()
    return job


def keep_lease_alive(database, job_id, token, stopped):
    while not stopped.wait(LEASE_HEARTBEAT_SECONDS):
        try:
            with database.session.begin() as db:
                leased(db, job_id, token).lease_expires_at = now() + LEASE
        except LeaseLost:
            return
        except SQLAlchemyError:
            log("worker", "lease_renewal", jobId=job_id, result="failed")


def execute(database, storage, model, inspect_game, job_id, token):
    def event(stage, outcome, message, *, agent=None, duration=None, advance_round=False, error_code=None):
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            job.current_stage = "assets" if stage in ASSET_STAGES else stage
            job.lease_expires_at = now() + LEASE
            if advance_round:
                job.rework_round += 1
            append_event(db, job, stage, outcome, message, agent=agent, duration=duration, error_code=error_code)

    def save_options(options):
        with database.session.begin() as db:
            leased(db, job_id, token).generation_options = options

    def fail(code, message):
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            finish_job(db, job, "failed", job.current_stage, code, message)

    def record_usage(usage):
        with database.session.begin() as db:
            db.add(ModelUsage(job_id=job_id, role=usage.role, model=usage.model, input_tokens=usage.input_tokens,
                              output_tokens=usage.output_tokens, estimated_cost=usage.estimated_cost,
                              currency=usage.currency))
        log("worker", "model.usage", jobId=job_id, agentName=usage.role, model=usage.model,
            result="reported" if usage.input_tokens is not None else "unavailable",
            inputTokens=usage.input_tokens, outputTokens=usage.output_tokens,
            estimatedCost=usage.estimated_cost, currency=usage.currency)

    stopped = Event()
    heartbeat = Thread(target=keep_lease_alive, args=(database, job_id, token, stopped), daemon=True)
    heartbeat.start()
    try:
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            game_id, version_id, prompt = job.game_id, job.planned_version_id, job.prompt
            image_keys = list(db.scalars(select(Asset.object_key).join(JobAsset)
                                         .where(JobAsset.job_id == job_id).order_by(JobAsset.position)))
            cover_key = db.get(Asset, job.cover_asset_id).object_key if job.cover_asset_id is not None else None
        images = [storage.get(key) for key in image_keys]
        cover_image = storage.get(cover_key) if cover_key is not None else None
        tracked_model = model.with_usage(record_usage) if isinstance(model, Model) else model
        result = run_workflow(prompt, images, tracked_model, inspect_game, event, save_options, cover_image=cover_image)
        if result["status"] != "succeeded":
            with database.session.begin() as db:
                finish_job(db, leased(db, job_id, token), result["status"], result["stage"],
                           result["error_code"], result["error_message"])
            return
        event("upload", "started", "上传游戏包")
        prefix, manifest_key = pack(storage, game_id, version_id, result["files"])
        for path, expected in result["files"].items():
            if storage.get(prefix + path) != expected:
                raise StorageUnavailable("Uploaded artifact differs")
        storage.get(manifest_key)
        plan = result["plan"]
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            db.add(GameVersion(id=version_id, game_id=game_id, job_id=job_id, source_type="generated",
                               title=plan.title, description=plan.description, tags=plan.tags, instructions=plan.instructions,
                               cover_path=result["cover_path"], manifest_key=manifest_key, object_prefix=prefix))
            finish_job(db, job, "succeeded", "completed")
    except LeaseLost:
        log("worker", "lease", jobId=job_id, result="lost")
    except ModelUnavailable as error:
        with database.session() as db:
            stage = db.get(GenerationJob, job_id).current_stage
        code = "CONTENT_REVIEW_UNAVAILABLE" if stage == "input_review" else error.code
        log("worker", "model_failure", jobId=job_id, stage=stage, result="failed", errorCode=error.code)
        fail(code, MODEL_FAILURE_MESSAGES.get(error.code, "模型服务暂时不可用"))
    except StorageUnavailable:
        fail("STORAGE_UNAVAILABLE", "对象存储暂时不可用")
    except Exception as error:
        log("worker", "failure", jobId=job_id, result="failed", reason=type(error).__name__)
        fail("GENERATION_FAILED", "生成过程出现错误")
    finally:
        stopped.set()
        heartbeat.join(timeout=1)


def run_worker(database, storage, model, inspect_game, stopped):
    log("worker", "start", result="ok")
    while not stopped.is_set():
        try:
            task = claim(database)
            if task:
                execute(database, storage, model, inspect_game, *task)
                continue
        except Exception as error:
            log("worker", "loop", result="failed", reason=type(error).__name__)
        stopped.wait(2)


def main():
    settings = Settings()
    database = Database(settings.database_url)
    storage = ObjectStorage(settings)
    model = Model(settings)
    inspect_game = partial(inspect, executable=settings.inspection_browser_executable)
    run_worker(database, storage, model, inspect_game, Event())


if __name__ == "__main__":
    main()
