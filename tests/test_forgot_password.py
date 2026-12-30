import os
import sys
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.base_class import Base
from app.main import app
from app.api.dependencies import get_db
from app.models.user import User, UserRole, PasswordResetAttempt
from app.core.security import get_password_hash


SQLALCHEMY_DATABASE_URL = "sqlite://"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_forgot_password_full_flow_and_24h_rate_limits(monkeypatch):
    sent_otps = []

    def fake_send_reset_email(to_email: str, otp_code: str, full_name: str | None = None):
        sent_otps.append((to_email, otp_code, full_name))

    monkeypatch.setattr("app.api.routes.auth.send_password_reset_otp_email", fake_send_reset_email)

    db = TestingSessionLocal()
    user = User(
        email="user@example.com",
        full_name="Test User",
        password_hash=get_password_hash("oldpassword123"),
        role=UserRole.USER,
        is_active=True,
    )
    banned_user = User(
        email="banned@example.com",
        full_name="Banned User",
        password_hash=get_password_hash("oldpassword123"),
        role=UserRole.USER,
        is_active=True,
        is_banned=True,
    )
    db.add_all([user, banned_user])
    db.commit()
    db.close()

    client = TestClient(app)
    headers = {"X-App-Secret": "SERVIZ_APP_PROD_SECRET_KEY_2026"}

    # Missing or unknown email returns 404
    assert (
        client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "unknown@example.com"},
            headers=headers,
        ).status_code
        == 404
    )

    # Banned user returns 403
    assert (
        client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "banned@example.com"},
            headers=headers,
        ).status_code
        == 403
    )

    # Request OTP for valid user (1st of 5)
    req_res = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "USER@example.com"},
        headers=headers,
    )
    assert req_res.status_code == 200
    assert req_res.json()["attempts_remaining"] == 4
    assert len(sent_otps) == 1
    otp = sent_otps[-1][1]
    assert len(otp) == 6

    # Wrong OTP fails and decrements verify attempts
    bad_verify = client.post(
        "/api/v1/auth/forgot-password/verify-otp",
        json={"email": "user@example.com", "otp": "000000" if otp != "000000" else "111111"},
        headers=headers,
    )
    assert bad_verify.status_code == 400
    assert "4 attempt(s) remaining" in bad_verify.json()["detail"]

    # Valid OTP returns reset_token
    verify_res = client.post(
        "/api/v1/auth/forgot-password/verify-otp",
        json={"email": "user@example.com", "otp": otp},
        headers=headers,
    )
    assert verify_res.status_code == 200
    reset_token = verify_res.json()["reset_token"]

    # Password mismatch and too-short password rejected
    assert (
        client.post(
            "/api/v1/auth/forgot-password/reset",
            json={
                "reset_token": reset_token,
                "new_password": "newpassword123",
                "confirm_password": "mismatchpassword",
            },
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/forgot-password/reset",
            json={
                "reset_token": reset_token,
                "new_password": "123",
                "confirm_password": "123",
            },
            headers=headers,
        ).status_code
        == 400
    )

    # Complete reset
    reset_res = client.post(
        "/api/v1/auth/forgot-password/reset",
        json={
            "reset_token": reset_token,
            "new_password": "NewStrongPassword!9",
            "confirm_password": "NewStrongPassword!9",
        },
        headers=headers,
    )
    assert reset_res.status_code == 200

    # Reset token cannot be reused
    reuse_res = client.post(
        "/api/v1/auth/forgot-password/reset",
        json={
            "reset_token": reset_token,
            "new_password": "AnotherPassword123",
            "confirm_password": "AnotherPassword123",
        },
        headers=headers,
    )
    assert reuse_res.status_code == 400

    # Old password fails, new password succeeds
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": "user@example.com", "password": "oldpassword123"},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": "user@example.com", "password": "NewStrongPassword!9"},
            headers=headers,
        ).status_code
        == 200
    )

    # Remaining 4 requests in 24h succeed, 6th request is blocked with 429
    for _ in range(4):
        assert (
            client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "user@example.com"},
                headers=headers,
            ).status_code
            == 200
        )

    blocked = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "user@example.com"},
        headers=headers,
    )
    assert blocked.status_code == 429

    # 4 more wrong OTP verifications (total 5 in 24h) lock OTP verification with 429
    for i in range(4):
        wrong_res = client.post(
            "/api/v1/auth/forgot-password/verify-otp",
            json={"email": "user@example.com", "otp": "999999"},
            headers=headers,
        )
        assert wrong_res.status_code == (429 if i == 3 else 400)

    # Even a correct OTP is invalidated once locked
    latest_otp = sent_otps[-1][1]
    assert (
        client.post(
            "/api/v1/auth/forgot-password/verify-otp",
            json={"email": "user@example.com", "otp": latest_otp},
            headers=headers,
        ).status_code
        == 429
    )

    # Attempts older than 24 hours no longer block new requests
    db = TestingSessionLocal()
    old_ts = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=25)
    db.query(PasswordResetAttempt).update({"created_at": old_ts})
    db.commit()
    db.close()

    after_24h = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "user@example.com"},
        headers=headers,
    )
    assert after_24h.status_code == 200
    assert after_24h.json()["attempts_remaining"] == 4

    # Remember-me flag controls JWT lifetime (30 days vs 12 hours)
    from jose import jwt as jose_jwt
    from app.core.config import settings as app_settings

    long_login = client.post(
        "/api/v1/auth/login",
        data={
            "username": "user@example.com",
            "password": "NewStrongPassword!9",
            "remember_me": "true",
        },
        headers=headers,
    )
    assert long_login.status_code == 200
    long_claims = jose_jwt.get_unverified_claims(long_login.json()["access_token"])

    short_login = client.post(
        "/api/v1/auth/login",
        data={
            "username": "user@example.com",
            "password": "NewStrongPassword!9",
            "remember_me": "false",
        },
        headers=headers,
    )
    assert short_login.status_code == 200
    short_claims = jose_jwt.get_unverified_claims(short_login.json()["access_token"])

    # 30 days (~2,592,000s) vs 12 hours (~43,200s)
    assert long_claims["exp"] - short_claims["exp"] > 20 * 24 * 3600
