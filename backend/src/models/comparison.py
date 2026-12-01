from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow
from src.models.dataset import DatasetRows


class Comparison(Base):
    """同一测次双机读数的对照记录版本（按内容哈希去重，只追加不改写）。

    计算单提交时会把所用对照行快照进 ``Run.comparison_snapshot``，
    因此原计算单重试始终沿用当时的对照记录；晚到的对照以新的
    Comparison 版本登记，供新计算单重算待判批。
    """

    __tablename__ = "comparisons"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    checksum: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    rows: Mapped[list] = mapped_column(DatasetRows())
    author: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
