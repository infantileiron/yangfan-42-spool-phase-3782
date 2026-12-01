import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session, redis
from src.constants.workflow import Stage
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import comparisons, datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def wake(run_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)


def _snapshot(db, comparison_id):
    if not comparison_id:
        return None, None
    comparison = comparisons.require(db, comparison_id)
    return comparison.id, {
        "comparison_id": comparison.id,
        "checksum": comparison.checksum,
        "name": comparison.name,
        "rows": comparison.rows,
    }


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        datasets.require(db, body.dataset_id)
        comparison_id, snapshot = _snapshot(db, body.comparison_id)
        run = Run(
            dataset_id=body.dataset_id, label=body.label, parameter=body.parameter, actor=actor,
            comparison_id=comparison_id, comparison_snapshot=snapshot,
        )
        db.add(run)
        db.flush()
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
    wake(response["id"])
    return response


def retry(run_id, actor):
    """重试原计算单：重置排队状态，但锁定提交时的对照记录快照不变。

    晚到的对照记录不会换入这张原计算单；需要采用新对照请走 ``recompute``。
    """
    old_artifact = None
    with Session.begin() as db:
        run = require(db, run_id)
        if run.status in (Stage.QUEUED.value, Stage.RUNNING.value):
            raise HTTPException(409, "计算单仍在排队或计算中，不能重复重试。")
        old_artifact = run.artifact
        run.status = Stage.QUEUED.value
        run.error = None
        run.result = None
        run.artifact = None
        run.lease = None
        run.attempts = 0
        run.started_at = None
        run.finished_at = None
        # 刻意保留 comparison_id / comparison_snapshot / source_run_id：
        # 原计算单重试不改换当时的对照记录。
        record(db, actor, "run_retried", run.id)
        response = run_view(run)
    if old_artifact:
        (ARTIFACTS / old_artifact).unlink(missing_ok=True)
    wake(response["id"])
    return response


def recompute(run_id, body, actor):
    """对照记录补齐后重算待判批：基于原计算单的数据集与参数开一张新计算单。

    新单默认采用最新登记的对照记录版本（也可用 ``comparison_id`` 指定），
    并记录 ``source_run_id``  lineage；原计算单及其快照保持不动。
    """
    requested = getattr(body, "comparison_id", None)
    label_override = getattr(body, "label", None)
    with Session.begin() as db:
        source = require(db, run_id)
        if source.status in (Stage.QUEUED.value, Stage.RUNNING.value):
            raise HTTPException(409, "原计算单尚未完成，暂不能基于它重算。")
        if requested:
            comparison = comparisons.require(db, requested)
        else:
            comparison = comparisons.latest(db)
            if comparison is None:
                raise HTTPException(422, "尚无对照记录，请先导入补齐后的双机对照记录。")
        snapshot = {
            "comparison_id": comparison.id,
            "checksum": comparison.checksum,
            "name": comparison.name,
            "rows": comparison.rows,
        }
        label = (label_override.strip() if label_override and label_override.strip() else f"{source.label}·对照补齐重算")[:100]
        run = Run(
            dataset_id=source.dataset_id, label=label, parameter=source.parameter, actor=actor,
            comparison_id=comparison.id, comparison_snapshot=snapshot, source_run_id=source.id,
        )
        db.add(run)
        db.flush()
        record(db, actor, "run_recomputed", run.id)
        record(db, actor, "run_recompute_source", source.id)
        response = run_view(run)
    wake(response["id"])
    return response
