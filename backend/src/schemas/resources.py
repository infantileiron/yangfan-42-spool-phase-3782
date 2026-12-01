from datetime import datetime, timezone


def utc(value: datetime | None):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def dataset_view(dataset, include_rows=False):
    item = {
        "id": dataset.id, "name": dataset.name, "count": len(dataset.rows),
        "checksum": dataset.checksum, "author": dataset.author, "created_at": utc(dataset.created_at),
    }
    if include_rows:
        item["rows"] = dataset.rows
    return item


def comparison_view(comparison, include_rows=False):
    item = {
        "id": comparison.id, "name": comparison.name, "count": len(comparison.rows),
        "checksum": comparison.checksum, "author": comparison.author,
        "created_at": utc(comparison.created_at),
    }
    if include_rows:
        item["rows"] = comparison.rows
    return item


def run_view(run, include_result=False):
    item = {
        "id": run.id, "dataset_id": run.dataset_id, "label": run.label, "parameter": run.parameter,
        "status": run.status, "error": run.error, "actor": run.actor,
        "comparison_id": getattr(run, "comparison_id", None),
        "source_run_id": getattr(run, "source_run_id", None),
        "comparison_snapshot": (
            {"comparison_id": run.comparison_snapshot.get("comparison_id"),
             "checksum": run.comparison_snapshot.get("checksum"),
             "name": run.comparison_snapshot.get("name"),
             "row_count": len(run.comparison_snapshot.get("rows") or [])}
            if getattr(run, "comparison_snapshot", None) else None
        ),
        "created_at": utc(run.created_at), "started_at": utc(run.started_at),
        "finished_at": utc(run.finished_at),
    }
    if include_result:
        item["result"] = run.result
    return item


def review_view(review):
    return {
        "id": review.id, "run_id": review.run_id, "decision": review.decision,
        "samples": review.samples, "note": review.note, "reviewer": review.reviewer,
        "created_at": utc(review.created_at),
    }


def audit_view(event):
    return {"actor": event.actor, "action": event.action, "subject": event.subject, "created_at": utc(event.created_at)}
