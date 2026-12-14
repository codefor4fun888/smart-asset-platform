"""Authentication primitives. No database access or HTTP routes in this module."""
import hashlib
import os
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from email_validator import EmailNotValidError, validate_email

# Explicitly bounded memory for Cloud Run; passwords use Argon2id by default.
_PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def normalize_email(value: str) -> str:
    """Validate syntax and the exact allowed domain, not mailbox ownership."""
    try:
        email = validate_email(value.strip(), check_deliverability=False,
                               allow_smtputf8=False).normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError("Invalid email address") from exc
    domains = {d.strip().lower() for d in
               os.getenv("AUTH_ALLOWED_DOMAINS", "temple.edu").split(",")
               if d.strip()}
    if email.rsplit("@", 1)[1] not in domains or len(email) > 254:
        raise ValueError("Registration email domain is not allowed")
    return email


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 128:
        raise ValueError("Password must contain 12 to 128 characters")
    return _PASSWORDS.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    if not 1 <= len(password) <= 128:
        return False
    try:
        return _PASSWORDS.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    """Random 256-bit bearer credential. Store only its digest in PostgreSQL."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _fernet() -> Fernet:
    key = os.getenv("AUTH_TOTP_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("TOTP encryption key is not configured")
    return Fernet(key.encode("ascii"))


def encrypt_totp_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_totp_secret(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode("ascii")).decode("ascii")
