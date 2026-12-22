import logging
from logging.handlers import RotatingFileHandler

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import sessionmaker

from .config import DB_PATH, LOG_DIR

logger = logging.getLogger("mps")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)

metadata = MetaData()
engine = None
SessionLocal = None


def _attach_listener(eng):
    @event.listens_for(eng, "connect")
    def _set_pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


def init_engine():
    global engine, SessionLocal
    if engine is not None:
        engine.dispose()
    engine = create_engine(
        f"sqlite:///{DB_PATH}",
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
        future=True,
    )
    _attach_listener(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    return engine


def get_session():
    if SessionLocal is None:
        init_engine()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def reset_engine():
    return init_engine()
