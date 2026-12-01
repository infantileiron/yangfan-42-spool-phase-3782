from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import Stage
from src.models.base import Base, new_id, utcnow


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    parameter: Mapped[float]
    actor: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default=Stage.QUEUED.value, index=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifact: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    #: 本次计算使用的对照记录版本（可空：旧口径计算不使用双机对照）。
    comparison_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    #: 提交时锁定的对照行快照；原计算单重试只认这份快照，不换用晚到记录。
    comparison_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: 补齐对照后“重算待判批”产生的新计算单，指向原计算单。
    source_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
