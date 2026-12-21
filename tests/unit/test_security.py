# tests/unit/test_security.py
import pytest

from src.core.security import hash_password, sign_ticket_qr, verify_password


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("StrongPass#2026")
    assert hashed != "StrongPass#2026"
    assert verify_password("StrongPass#2026", hashed) is True
    assert verify_password("WrongPass#2026", hashed) is False


def test_weak_password_rejected() -> None:
    with pytest.raises(ValueError):
        hash_password("weak")


def test_qr_signature_deterministic() -> None:
    sig1 = sign_ticket_qr("b-1", "m-1", "SEAT#VIP#A-01")
    sig2 = sign_ticket_qr("b-1", "m-1", "SEAT#VIP#A-01")
    assert sig1 == sig2
    assert len(sig1) == 64
