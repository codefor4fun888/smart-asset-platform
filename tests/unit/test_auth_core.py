from pathlib import Path
import importlib.util

import pytest
from cryptography.fernet import Fernet, InvalidToken

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("auth_core", ROOT / "app-processor" / "auth_core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


def test_temple_email_normalization(monkeypatch):
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "temple.edu")
    assert core.normalize_email(" Student@TEMPLE.EDU ") == "student@temple.edu"


@pytest.mark.parametrize("email", ["student@gmail.com", "student@temple.edu.example.com", "student@eviltemple.edu", "not-an-email", "student@sub.temple.edu"])
def test_reject_invalid_or_other_domains(monkeypatch, email):
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "temple.edu")
    with pytest.raises(ValueError):
        core.normalize_email(email)


def test_password_hash_and_verify():
    password = "synthetic-test-password-123"
    hashed = core.hash_password(password)
    assert hashed.startswith("$argon2id$")
    assert password not in hashed
    assert core.verify_password(password, hashed)
    assert not core.verify_password("incorrect-password", hashed)
    assert core.hash_password(password) != hashed


@pytest.mark.parametrize("password", ["short", "a" * 129])
def test_password_length(password):
    with pytest.raises(ValueError):
        core.hash_password(password)


def test_invalid_hash():
    assert not core.verify_password("test-password", "invalid-hash")


def test_tokens():
    a, b = core.new_token(), core.new_token()
    assert a != b
    assert len(core.token_hash(a)) == 64
    assert core.token_hash(a) == core.token_hash(a)
    assert core.token_hash(a) != core.token_hash(b)


def test_totp_secret_encryption(monkeypatch):
    monkeypatch.setenv("AUTH_TOTP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    secret = "JBSWY3DPEHPK3PXP"
    encrypted = core.encrypt_totp_secret(secret)
    assert secret not in encrypted
    assert core.decrypt_totp_secret(encrypted) == secret
    assert core.encrypt_totp_secret(secret) != encrypted
    monkeypatch.setenv("AUTH_TOTP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        core.decrypt_totp_secret(encrypted)


def test_encryption_fails_closed_without_key(monkeypatch):
    monkeypatch.delenv("AUTH_TOTP_ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError):
        core.encrypt_totp_secret("TESTSECRET")
