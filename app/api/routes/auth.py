from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from app.api.dependencies import get_db, get_current_user
from app.core import security
from app.core.config import settings
from app.models.user import User, UserRole
from app.schemas.user import UserCreate, User as UserSchema
from app.schemas.token import Token, VerifyOTP, ResendOTP
from jose import jwt
from datetime import datetime, timezone
import random
import string
from app.utils.email import send_otp_email

router = APIRouter()

@router.post("/admin/signup", response_model=UserSchema)
def create_mod(user_in: UserCreate, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == user_in.email).first()
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )
    # Moderators are created inactive until an Admin verifies them
    user = User(
        email=user_in.email,
        full_name=user_in.full_name,
        password_hash=security.get_password_hash(user_in.password),
        role=UserRole.MODERATOR,
        is_active=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@router.post("/signup", response_model=UserSchema)
def create_user(user_in: UserCreate, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == user_in.email).first()
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )
    user = User(
        email=user_in.email,
        full_name=user_in.full_name,
        password_hash=security.get_password_hash(user_in.password),
        role=UserRole.USER,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@router.post("/login", response_model=Token)
def login_access_token(
    db: Session = Depends(get_db), form_data: OAuth2PasswordRequestForm = Depends()
):
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not security.verify_password(form_data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    elif user.is_banned:
        raise HTTPException(status_code=403, detail="Account is banned")
    elif not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    
    # Check if the user is an ADMIN
    if user.role == UserRole.ADMIN:
        # Generate 6-digit OTP
        otp = "".join(random.choices(string.digits, k=6))
        user.otp_code = otp
        user.otp_expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
        db.commit()
        
        # Determine target email for OTP
        target_email = settings.ADMIN_OTP_EMAIL if user.email in [settings.ADMIN_EMAIL, "admin@servease.com"] else (user.email or settings.ADMIN_OTP_EMAIL)
        
        # Send OTP email
        send_otp_email(target_email, otp)
        
        # Create temp_token for OTP verification page session
        expire = datetime.now(timezone.utc) + timedelta(minutes=10)
        to_encode = {"exp": expire, "sub": str(user.id), "type": "temp_otp"}
        temp_token = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        
        return {
            "requires_otp": True,
            "temp_token": temp_token,
            "otp_email": target_email
        }
        
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(
            user.id, expires_delta=access_token_expires
        ),
        "token_type": "bearer",
    }

@router.post("/verify-otp", response_model=Token)
def verify_otp(data: VerifyOTP, db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(data.temp_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        token_type = payload.get("type")
        if token_type != "temp_otp":
            raise HTTPException(status_code=400, detail="Invalid token type")
        user_id = payload.get("sub")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired temporary session")
        
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.otp_code or user.otp_code != data.otp:
        raise HTTPException(status_code=400, detail="Incorrect OTP")
        
    otp_expires = user.otp_expires_at
    if otp_expires:
        if otp_expires.tzinfo is None:
            otp_expires = otp_expires.replace(tzinfo=timezone.utc)
        if otp_expires < datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="OTP has expired")
            
    # Clear OTP
    user.otp_code = None
    user.otp_expires_at = None
    db.commit()
    
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": security.create_access_token(
            user.id, expires_delta=access_token_expires
        ),
        "token_type": "bearer",
    }

@router.post("/resend-otp")
def resend_otp(data: ResendOTP, db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(data.temp_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        token_type = payload.get("type")
        if token_type != "temp_otp":
            raise HTTPException(status_code=400, detail="Invalid token type")
        user_id = payload.get("sub")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired temporary session")
        
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    # Generate new OTP
    otp = "".join(random.choices(string.digits, k=6))
    user.otp_code = otp
    user.otp_expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.commit()
    
    # Determine target email for OTP
    target_email = settings.ADMIN_OTP_EMAIL if user.email in [settings.ADMIN_EMAIL, "admin@servease.com"] else (user.email or settings.ADMIN_OTP_EMAIL)
    
    # Send email
    send_otp_email(target_email, otp)
    
    return {"message": "OTP resent successfully", "otp_email": target_email}

@router.get("/me", response_model=UserSchema)
def read_users_me(current_user: User = Depends(get_current_user)):
    return current_user

from pydantic import BaseModel

class PhoneUpdate(BaseModel):
    phone_number: str

class PushTokenUpdate(BaseModel):
    push_token: str

@router.put("/me/phone", response_model=UserSchema)
def update_phone_number(data: PhoneUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    current_user.phone_number = data.phone_number
    db.commit()
    db.refresh(current_user)
    return current_user

@router.post("/push-token")
def update_push_token(data: PushTokenUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    current_user.push_token = data.push_token
    if current_user.partner_profile:
        current_user.partner_profile.push_token = data.push_token
    db.commit()
    db.refresh(current_user)
    return {"message": "Push token updated successfully"}

import httpx
from fastapi.responses import RedirectResponse, HTMLResponse
import secrets
from urllib.parse import quote, unquote

@router.get("/google/login")
def google_login(prompt: str = "select_account", redirect_url: str | None = None):
    client_id = settings.GOOGLE_CLIENT_ID
    if not client_id:
        raise HTTPException(status_code=500, detail="Google OAuth not configured")
        
    redirect_uri = f"{settings.SERVER_HOST}/api/v1/auth/google/callback"
    target_redirect = redirect_url if redirect_url else f"{settings.FRONTEND_HOST}/login"
    state = quote(target_redirect, safe="")
    
    prompt_param = prompt if prompt else "select_account"
    google_auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?response_type=code&client_id={client_id}&redirect_uri={redirect_uri}&scope=openid%20email%20profile&access_type=offline&state={state}&prompt={prompt_param}"
    
    return RedirectResponse(google_auth_url)

@router.get("/google/callback")
async def google_callback(code: str, state: str | None = None, db: Session = Depends(get_db)):
    client_id = settings.GOOGLE_CLIENT_ID
    client_secret = getattr(settings, 'GOOGLE_CLIENT_SECRET', '')
    redirect_uri = f"{settings.SERVER_HOST}/api/v1/auth/google/callback"

    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_res.status_code != 200:
            error_details = token_res.text
            raise HTTPException(status_code=400, detail=f"Failed to authenticate with Google: {error_details}")
            
        token_data = token_res.json()
        
        # Fast extraction of user info directly from id_token to avoid second HTTP round-trip
        email = None
        full_name = None
        id_token = token_data.get("id_token")
        if id_token:
            try:
                claims = jwt.get_unverified_claims(id_token)
                email = claims.get("email")
                full_name = claims.get("name") or f"{claims.get('given_name', '')} {claims.get('family_name', '')}".strip() or None
            except Exception:
                pass

        # Fallback to userinfo endpoint only if id_token claims were missing
        if not email and "access_token" in token_data:
            user_res = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {token_data['access_token']}"}
            )
            if user_res.status_code == 200:
                user_info = user_res.json()
                email = user_info.get("email")
                full_name = user_info.get("name") or full_name

        if not email:
            raise HTTPException(status_code=400, detail="Google account has no email")
            
        user = db.query(User).filter(User.email == email).first()
        is_new_user = False
        if not user:
            # Create user
            is_new_user = True
            random_pass = secrets.token_urlsafe(32)
            user = User(
                email=email,
                full_name=full_name,
                password_hash=security.get_password_hash(random_pass),
                role=UserRole.USER,
                is_active=True
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        elif not user.full_name and full_name:
            user.full_name = full_name
            db.commit()
            db.refresh(user)

        # Determine destination URL from state, fallback to frontend login
        target_redirect = unquote(state) if state else f"{settings.FRONTEND_HOST}/login"
        delimiter = "&" if "?" in target_redirect else "?"

        if user.is_banned:
            err_msg = quote("Account is banned")
            return RedirectResponse(f"{target_redirect}{delimiter}error={err_msg}")
        if not user.is_active:
            err_msg = quote("Inactive user")
            return RedirectResponse(f"{target_redirect}{delimiter}error={err_msg}")
            
        access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        token = security.create_access_token(
            user.id, expires_delta=access_token_expires
        )
        
        is_new_flag = "true" if (is_new_user or not user.phone_number) else "false"
        final_redirect_url = f"{target_redirect}{delimiter}token={token}&is_new={is_new_flag}"
        
        # For mobile custom scheme redirects (e.g. serviz://), return a branded fast HTML auto-redirect
        # to prevent Android Chrome Custom Tabs from showing a "Continue to app" intent prompt
        is_mobile_scheme = not target_redirect.startswith("http://") and not target_redirect.startswith("https://")
        if is_mobile_scheme or target_redirect.startswith("serviz://"):
            html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Connecting to Serviz...</title>
    <style>
        body {{
            background-color: #0E0E12;
            color: #FFFFFF;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            height: 100vh;
            margin: 0;
            padding: 24px;
            box-sizing: border-box;
            text-align: center;
        }}
        .spinner {{
            width: 44px;
            height: 44px;
            border: 3px solid rgba(212, 147, 58, 0.2);
            border-top-color: #D4933A;
            border-radius: 50%;
            animation: spin 0.8s linear infinite;
            margin-bottom: 24px;
        }}
        @keyframes spin {{ 0% {{ transform: rotate(0deg); }} 100% {{ transform: rotate(360deg); }} }}
        .title {{ font-size: 20px; font-weight: 700; color: #FFFFFF; margin-bottom: 8px; letter-spacing: 0.2px; }}
        .subtitle {{ font-size: 13px; color: #8E8E98; margin-bottom: 28px; line-height: 18px; }}
        .btn {{
            background: linear-gradient(135deg, #D4933A, #B87B28);
            color: #0E0E12;
            padding: 13px 32px;
            border-radius: 28px;
            text-decoration: none;
            font-weight: 700;
            font-size: 14px;
            box-shadow: 0 4px 16px rgba(212, 147, 58, 0.3);
            display: inline-block;
        }}
    </style>
</head>
<body>
    <div class="spinner"></div>
    <div class="title">Authenticating with Serviz</div>
    <div class="subtitle">Opening the Serviz app to complete your login...</div>
    <a href="{final_redirect_url}" class="btn" id="openBtn">Open Serviz</a>
    <script>
        window.location.replace("{final_redirect_url}");
        setTimeout(function() {{
            window.location.href = "{final_redirect_url}";
        }}, 300);
    </script>
</body>
</html>"""
            return HTMLResponse(content=html_content, status_code=200)

        return RedirectResponse(final_redirect_url)
