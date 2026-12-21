import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta

from jose import JWTError, jwt
from passlib.context import CryptContext

from src.core.config import settings

pwd_context = CryptContext(schemes=["argon2", "bcrypt"], deprecated="auto")

# Verified against when the email is unknown, so a failed login costs the same
# time whether or not the account exists (prevents user enumeration by timing).
_DUMMY_HASH = pwd_context.hash("Dummy#Password-For-Timing-1")


def validate_password(password: str) -> None:
    """
    Validate the password against the defined security requirements.
    Raises a ValueError if the password does not meet the requirements.
    """
    if not (8 <= len(password) <= 128):
        raise ValueError("Password must be between 8 and 128 characters long.")

    if not (
        re.search(r"[A-Z]", password)
        and re.search(r"[a-z]", password)
        and re.search(r"\d", password)
        and re.search(r"[^A-Za-z0-9]", password)
    ):
        raise ValueError(
            "Password must contain at least one uppercase letter, one lowercase letter, "
            "one digit, and one special character."
        )


def hash_password(password: str) -> str:
    validate_password(password)
    return str(pwd_context.hash(password))


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    if hashed_password is None:
        pwd_context.verify(plain_password, _DUMMY_HASH)
        return False
    return bool(pwd_context.verify(plain_password, hashed_password))


def create_token(subject: str, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return str(jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm))


def decode_token(token: str, expected_type: str) -> str:
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise ValueError("Invalid or expired token.") from exc
    if payload.get("type") != expected_type or not payload.get("sub"):
        raise ValueError("Invalid token claims.")
    return str(payload["sub"])


def sign_ticket_qr(booking_id: str, match_id: str, seat_sk: str) -> str:
    """
    Generate a secure HMAC signature for the ticket QR code.
    """
    message = f"{booking_id}:{match_id}:{seat_sk}".encode()
    return hmac.new(settings.jwt_secret_key.encode(), message, hashlib.sha256).hexdigest()


def verify_ticket_qr(booking_id: str, match_id: str, seat_sk: str, signature: str) -> bool:
    return hmac.compare_digest(sign_ticket_qr(booking_id, match_id, seat_sk), signature)
