from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum
from sqlalchemy.orm import relationship
import enum
from datetime import datetime, timezone
from app.db.base_class import Base

class UserRole(str, enum.Enum):
    GUEST = "GUEST"
    USER = "USER"
    PARTNER = "PARTNER"
    MODERATOR = "MODERATOR"
    ADMIN = "ADMIN"

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(Enum(UserRole), default=UserRole.USER, nullable=False)
    is_active = Column(Boolean, default=True)
    is_banned = Column(Boolean, default=False)
    otp_code = Column(String, nullable=True)
    otp_expires_at = Column(DateTime, nullable=True)
    reset_otp_code = Column(String, nullable=True)
    reset_otp_expires_at = Column(DateTime, nullable=True)
    phone_number = Column(String, nullable=True)
    push_token = Column(String, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    partner_profile = relationship("PartnerProfile", back_populates="user", uselist=False)
    activity_logs = relationship("ActivityLog", back_populates="user")


class PasswordResetAttempt(Base):
    __tablename__ = "password_reset_attempts"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, index=True, nullable=False)
    attempt_type = Column(String, nullable=False)  # "request" | "verify_fail"
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), index=True)
