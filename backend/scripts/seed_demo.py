import json

from sqlalchemy import func, select

from migrations.bootstrap import migrate
from src.business.demo import comparison_demo_rows, demo_rows, legacy_rows
from src.business.profile import PROFILE
from src.config.settings import Session, engine
from src.constants.workflow import Role
from src.models.account import Account
from src.models.comparison import Comparison
from src.models.dataset import Dataset
from src.services import comparisons as comparison_service
from src.services.datasets import save_in
from src.utils.csv_data import parse_csv, render_csv
from src.utils.passwords import hash_password

PASSWORD = "Yangfan-demo-2026"


def _roundtrip(rows, columns):
    return parse_csv(render_csv(rows, [column["key"] for column in columns]), columns)


def seed():
    columns = PROFILE["columns"]
    rows = _roundtrip(demo_rows(), columns)
    comparison_rows = _roundtrip(comparison_demo_rows(), PROFILE["comparison_columns"])
    legacy = _roundtrip(legacy_rows(), columns)
    with Session.begin() as db:
        for role in Role:
            email = f"{role.value}@demo.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
        db.flush()
        item, created = save_in(db, PROFILE["seed_name"], rows, "seed", audit=False)
        legacy_item, legacy_created = save_in(
            db, PROFILE["legacy_seed_name"], legacy, "seed", audit=False
        )
        comparison_item, comparison_created = comparison_service.save_in(
            db, PROFILE["comparison_seed_name"], comparison_rows, "seed", audit=False
        )
        return {
            "accounts": db.scalar(select(func.count()).select_from(Account)),
            "datasets": db.scalar(select(func.count()).select_from(Dataset)),
            "comparisons": db.scalar(select(func.count()).select_from(Comparison)),
            "rows": len(item.rows), "checksum": item.checksum, "created": created,
            "legacy_rows": len(legacy_item.rows), "legacy_created": legacy_created,
            "comparison_rows": len(comparison_item.rows), "comparison_created": comparison_created,
            "comparison_id": comparison_item.id,
            "legacy_dataset_id": legacy_item.id,
        }


if __name__ == "__main__":
    migrate(engine)
    print(json.dumps(seed(), ensure_ascii=False))
