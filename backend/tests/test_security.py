from app.security import hash_password, verify_password


def test_password_hash_roundtrip():
    stored = hash_password("Admin@123456")
    assert stored.startswith("pbkdf2_sha256$260000$")
    assert verify_password("Admin@123456", stored)
    assert not verify_password("wrong-password", stored)


def test_password_hash_is_salted():
    assert hash_password("same") != hash_password("same")


def test_verify_password_tolerates_bad_hash():
    assert not verify_password("x", "not-a-valid-hash")
    assert not verify_password("x", "")
