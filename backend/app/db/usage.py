from datetime import datetime, timedelta, timezone, UTC

from pydantic import BaseModel
from sqlalchemy import func, select

from app.db.models import Asset, GenerationJob, ModelUsage, User, now


BEIJING_TIME = timezone(timedelta(hours=8))


class Quota(BaseModel):
    used: int
    limit: int


class EstimatedCost(BaseModel):
    currency: str
    amount: str


class UsageSummary(BaseModel):
    calls: int
    reportedCalls: int
    pricedCalls: int
    inputTokens: int
    outputTokens: int
    estimatedCosts: list[EstimatedCost]


class CreatorUsage(BaseModel):
    dailyJobs: Quota
    storageBytes: Quota
    resetsAt: datetime
    modelUsage: UsageSummary


def daily_window(at=None):
    local_time = (at or now()).astimezone(BEIJING_TIME)
    start = local_time.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    return start, start + timedelta(days=1)


def lock_creator_quota(db, creator_id):
    # Both admission checks lock the account before reading the usage totals.
    db.execute(select(User.id).where(User.id == creator_id).with_for_update(key_share=True)).scalar_one()


def image_storage_bytes(db, creator_id):
    return db.scalar(select(func.coalesce(func.sum(Asset.byte_size), 0)).where(Asset.owner_id == creator_id))


def submitted_jobs(db, creator_id, start, end):
    return db.scalar(select(func.count()).select_from(GenerationJob).where(
        GenerationJob.owner_id == creator_id, GenerationJob.created_at >= start, GenerationJob.created_at < end,
    ))


def summarize_model_usage(db, *, job_id=None, creator_id=None, start=None, end=None):
    query = select(
        ModelUsage.currency, func.count(), func.count(ModelUsage.input_tokens), func.count(ModelUsage.estimated_cost),
        func.coalesce(func.sum(ModelUsage.input_tokens), 0), func.coalesce(func.sum(ModelUsage.output_tokens), 0),
        func.sum(ModelUsage.estimated_cost),
    ).group_by(ModelUsage.currency).order_by(ModelUsage.currency)
    if job_id is not None:
        query = query.where(ModelUsage.job_id == job_id)
    else:
        query = query.join(GenerationJob, GenerationJob.id == ModelUsage.job_id).where(
            GenerationJob.owner_id == creator_id, ModelUsage.created_at >= start, ModelUsage.created_at < end,
        )

    summary = UsageSummary(calls=0, reportedCalls=0, pricedCalls=0, inputTokens=0, outputTokens=0, estimatedCosts=[])
    for currency, calls, reported, priced, input_tokens, output_tokens, cost in db.execute(query):
        summary.calls += calls
        summary.reportedCalls += reported
        summary.pricedCalls += priced
        summary.inputTokens += int(input_tokens)
        summary.outputTokens += int(output_tokens)
        if cost is not None:
            summary.estimatedCosts.append(EstimatedCost(currency=currency, amount=format(cost.normalize(), "f")))
    return summary
