from datetime import timedelta
from functools import partial
from time import sleep
from uuid import uuid4

from sqlalchemy import select

from app.agents.inspect import inspect
from app.agents.model import Model, ModelUnavailable
from app.agents.workflow import run_workflow
from app.core.config import Settings
from app.core.logging import log
from app.db.events import append_event
from app.db.models import Asset, GameVersion, GenerationJob, JobAsset, now
from app.db.session import Database
from app.runtime.manifest import pack
from app.storage.oss import ObjectStorage, StorageUnavailable


LEASE = timedelta(minutes=6)
ASSET_STAGES = {"art", "music", "sound_effects", "animation"}


class LeaseLost(Exception):
    pass


def claim(database):
    with database.session.begin() as db:
        expired = db.scalars(select(GenerationJob).where(
            GenerationJob.status == "running", GenerationJob.lease_expires_at <= now()
        ).with_for_update(skip_locked=True)).all()
        for job in expired:
            conclude(db, job, "failed", job.current_stage, "WORKER_TIMEOUT", "任务超时，请重新提交")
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


def conclude(db, job, status, stage, code=None, message=None):
    job.status, job.current_stage = status, stage
    job.finished_at = now()
    job.error_code, job.error_message = code, message
    append_event(db, job, stage, status, message or "游戏已就绪", error_code=code)
    job.lease_token = job.lease_expires_at = None


def execute(database, storage, model, inspect_game, job_id, token):
    def event(stage, outcome, message, *, agent=None, duration=None, advance_round=False):
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            job.current_stage = "assets" if stage in ASSET_STAGES else stage
            job.lease_expires_at = now() + LEASE
            if advance_round:
                job.rework_round += 1
            append_event(db, job, stage, outcome, message, agent=agent, duration=duration)

    def save_options(options):
        with database.session.begin() as db:
            leased(db, job_id, token).generation_options = options

    def fail(code, message):
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            conclude(db, job, "failed", job.current_stage, code, message)

    try:
        with database.session.begin() as db:
            job = leased(db, job_id, token)
            game_id, version_id, prompt = job.game_id, job.planned_version_id, job.prompt
            image_keys = list(db.scalars(select(Asset.object_key).join(JobAsset)
                                         .where(JobAsset.job_id == job_id).order_by(JobAsset.position)))
        images = [storage.get(key) for key in image_keys]
        result = run_workflow(prompt, images, model, inspect_game, event, save_options)
        if result["status"] != "succeeded":
            with database.session.begin() as db:
                conclude(db, leased(db, job_id, token), result["status"], result["stage"],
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
                               cover_path="assets/cover.webp", manifest_key=manifest_key, object_prefix=prefix))
            conclude(db, job, "succeeded", "completed")
    except LeaseLost:
        log("worker", "lease", jobId=job_id, result="lost")
    except ModelUnavailable:
        with database.session() as db:
            stage = db.get(GenerationJob, job_id).current_stage
        code = "CONTENT_REVIEW_UNAVAILABLE" if stage == "input_review" else "MODEL_UNAVAILABLE"
        fail(code, "模型服务暂时不可用")
    except StorageUnavailable:
        fail("STORAGE_UNAVAILABLE", "对象存储暂时不可用")
    except Exception as error:
        log("worker", "failure", jobId=job_id, result="failed", reason=type(error).__name__)
        fail("GENERATION_FAILED", "生成过程出现错误")


def main():
    settings = Settings()
    database = Database(settings.database_url)
    storage = ObjectStorage(settings)
    model = Model(settings)
    inspect_game = partial(inspect, executable=settings.inspection_browser_executable)
    log("worker", "start", result="ok")
    while True:
        try:
            task = claim(database)
            if task:
                execute(database, storage, model, inspect_game, *task)
                continue
        except Exception as error:
            log("worker", "loop", result="failed", reason=type(error).__name__)
        sleep(2)


if __name__ == "__main__":
    main()
