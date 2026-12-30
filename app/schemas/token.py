from pydantic import BaseModel, EmailStr
from typing import Optional

class Token(BaseModel):
    access_token: Optional[str] = None
    token_type: Optional[str] = None
    requires_otp: Optional[bool] = False
    temp_token: Optional[str] = None
    otp_email: Optional[str] = None

class TokenPayload(BaseModel):
    sub: Optional[str] = None

class VerifyOTP(BaseModel):
    temp_token: str
    otp: str

class ResendOTP(BaseModel):
    temp_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordVerifyOTP(BaseModel):
    email: EmailStr
    otp: str


class ResetPasswordRequest(BaseModel):
    reset_token: str
    new_password: str
    confirm_password: str

