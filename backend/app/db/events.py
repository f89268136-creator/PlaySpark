from app.core.logging import log
from app.db.models import JobEvent


def append_event(db, job, stage, outcome, message, *, agent=None, duration=None, error_code=None):
    job.last_event_seq = (job.last_event_seq or 0) + 1
    db.add(JobEvent(job_id=job.id, seq=job.last_event_seq, stage=stage, outcome=outcome,
                    message=message, agent_name=agent, duration_ms=duration, error_code=error_code,
                    rework_round=job.rework_round or 0))
    log("worker" if job.lease_token else "api", "job.step", jobId=job.id, gameId=job.game_id,
        versionId=job.planned_version_id, stage=stage, result=outcome, agentName=agent,
        durationMs=duration, errorCode=error_code, reworkRound=job.rework_round or 0)
