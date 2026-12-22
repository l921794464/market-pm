import pytest
from sqlalchemy import insert, update, delete

from app.models import audit_logs, now_iso


def _insert(db):
    db.execute(insert(audit_logs).values(
        username="tester", action="CREATE", resource_type="projects",
        resource_key="X1", result="success", detail="{}", created_at=now_iso(),
    ))
    db.commit()


def test_audit_log_can_be_appended(temp_db):
    _insert(temp_db)
    rows = temp_db.execute(audit_logs.select()).mappings().all()
    assert len(rows) == 1
    assert rows[0]["action"] == "CREATE"


def test_audit_log_update_is_blocked(temp_db):
    _insert(temp_db)
    with pytest.raises(Exception) as exc:
        temp_db.execute(update(audit_logs).values(action="UPDATE"))
        temp_db.commit()
    temp_db.rollback()
    assert "append-only" in str(exc.value)


def test_audit_log_delete_is_blocked(temp_db):
    _insert(temp_db)
    with pytest.raises(Exception) as exc:
        temp_db.execute(delete(audit_logs))
        temp_db.commit()
    temp_db.rollback()
    assert "append-only" in str(exc.value)
