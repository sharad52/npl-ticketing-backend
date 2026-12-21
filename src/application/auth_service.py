# src/application/auth_service.py
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.security import create_token, decode_token, hash_password, verify_password
from src.infrastructure.db.models import User


class EmailAlreadyRegisteredError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _issue_tokens(user_id: str) -> dict[str, str]:
    return {
        "access_token": create_token(
            user_id, "access", timedelta(minutes=settings.access_token_expire_minutes)
        ),
        "refresh_token": create_token(
            user_id, "refresh", timedelta(days=settings.refresh_token_expire_days)
        ),
        "token_type": "bearer",
    }


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def register_user(self, email: str, full_name: str, password: str) -> User:
        """Raises ValueError for a weak password, EmailAlreadyRegisteredError on duplicates."""
        email = _normalize_email(email)
        hashed = hash_password(password)
        if await self.db.scalar(select(User).where(User.email == email)) is not None:
            raise EmailAlreadyRegisteredError("Email already registered.")
        user = User(email=email, full_name=full_name.strip(), hashed_password=hashed)
        self.db.add(user)
        try:
            await self.db.commit()
        except IntegrityError as exc:  # concurrent registration with the same email
            await self.db.rollback()
            raise EmailAlreadyRegisteredError("Email already registered.") from exc
        await self.db.refresh(user)
        return user

    async def authenticate(self, email: str, password: str) -> dict[str, str]:
        user = await self.db.scalar(select(User).where(User.email == _normalize_email(email)))
        password_ok = verify_password(password, user.hashed_password if user else None)
        if user is None or not password_ok or not user.is_active:
            raise InvalidCredentialsError("Invalid email or password.")
        return _issue_tokens(str(user.id))

    async def refresh_tokens(self, refresh_token: str) -> dict[str, str]:
        try:
            user_id = decode_token(refresh_token, expected_type="refresh")
        except ValueError as exc:
            raise InvalidCredentialsError(str(exc)) from exc
        user = await self.get_active_user(user_id)
        if user is None:
            raise InvalidCredentialsError("Account is no longer active.")
        return _issue_tokens(str(user.id))

    async def get_active_user(self, user_id: str) -> User | None:
        try:
            uid = uuid.UUID(user_id)
        except ValueError:
            return None
        user = await self.db.get(User, uid)
        return user if user is not None and user.is_active else None
