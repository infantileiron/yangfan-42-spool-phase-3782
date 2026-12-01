from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.config.settings import Session
from src.models.comparison import Comparison
from src.schemas.resources import comparison_view
from src.services.audit import record
from src.utils.csv_data import digest, parse_csv


def require(db, comparison_id):
    comparison = db.get(Comparison, comparison_id)
    if comparison is None:
        raise HTTPException(404, "对照记录版本不存在。")
    return comparison


def list_comparisons():
    with Session() as db:
        return [comparison_view(item) for item in db.scalars(
            select(Comparison).order_by(Comparison.created_at.desc(), Comparison.id.desc())
        )]


def latest(db):
    return db.scalar(select(Comparison).order_by(Comparison.created_at.desc(), Comparison.id.desc()).limit(1))


def save_in(db, name, rows, author, audit=True):
    checksum = digest(rows)
    existing = db.scalar(select(Comparison).where(Comparison.checksum == checksum))
    if existing is not None:
        return existing, False
    item = Comparison(name=name, checksum=checksum, rows=rows, author=author)
    try:
        with db.begin_nested():
            db.add(item)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(Comparison).where(Comparison.checksum == checksum).with_for_update())
        if existing is None:
            raise
        return existing, False
    if audit:
        record(db, author, "comparison_imported", item.id)
    return item, True


def ingest(name, contents, author):
    try:
        rows = parse_csv(contents, PROFILE["comparison_columns"])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with Session.begin() as db:
        item, created = save_in(db, name, rows, author)
        return {**comparison_view(item), "created": created}
