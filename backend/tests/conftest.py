import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import db as dbmod  # noqa: E402
from app.models import create_schema  # noqa: E402


@pytest.fixture()
def temp_db(tmp_path):
    """在临时 SQLite 上建完整表结构，并临时接管全局 engine，结束后恢复。"""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    old_engine, old_session = dbmod.engine, dbmod.SessionLocal
    dbmod.engine = engine
    dbmod.SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    try:
        create_schema()
        db = dbmod.SessionLocal()
        try:
            yield db
        finally:
            db.close()
    finally:
        engine.dispose()
        dbmod.engine, dbmod.SessionLocal = old_engine, old_session
