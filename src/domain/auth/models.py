# src/domain/auth/models.py
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: UUID
    email: str
    full_name: str
    is_active: bool = True
