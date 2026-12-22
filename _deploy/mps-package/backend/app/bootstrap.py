from sqlalchemy import func, select

from .models import now_iso, users
from .security import hash_password


def seed_admin(db):
    count = db.execute(select(func.count()).select_from(users)).scalar() or 0
    if count:
        return None
    db.execute(users.insert().values(
        username="admin", display_name="系统管理员",
        password_hash=hash_password("Admin@123456"), role="admin",
        is_active=True, must_change_password=True, created_at=now_iso(),
    ))
    db.commit()
    return "admin"
