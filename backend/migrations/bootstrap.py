"""Initial schema for a fresh Compose volume.

``create_all`` 负责新库建表；对已存在的旧库，这里按列检查补齐本任务新增的
``runs`` 列（项目未引入 Alembic，保持与 bootstrap 一致的轻量迁移方式）。
"""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.comparison import Comparison
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Comparison, Run, Review, Event)

#: 旧库 runs 表需要补的列：列名 -> 建列 DDL（MySQL 8 与 SQLite 均接受这些类型名）。
RUN_ADDED_COLUMNS = {
    "comparison_id": "VARCHAR(36)",
    "comparison_snapshot": "JSON",
    "source_run_id": "VARCHAR(36)",
}


def ensure_run_columns(engine):
    inspector = inspect(engine)
    if "runs" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("runs")}
    with engine.begin() as connection:
        for name, ddl in RUN_ADDED_COLUMNS.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE runs ADD COLUMN {name} {ddl}"))


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    ensure_run_columns(engine)
