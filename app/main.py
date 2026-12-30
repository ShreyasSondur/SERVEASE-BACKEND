from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.db.base_class import Base
from app.db.session import engine
from app.api.routes import auth, partner, services, deals, search, admin, catalog, contact, ads

# Create database tables (For production, Alembic is recommended)
Base.metadata.create_all(bind=engine)
# Live reload trigger


from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database columns for OTP exist
    from app.db.session import engine
    from sqlalchemy import text
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS otp_code VARCHAR;"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS otp_expires_at TIMESTAMP;"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_otp_code VARCHAR;"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_otp_expires_at TIMESTAMP;"))
    except Exception as e:
        print(f"Error altering users table: {e}")

    # Initialize Admin User on startup
    from app.db.session import SessionLocal
    from app.models.user import User, UserRole
    from app.core.security import get_password_hash
    
    db = SessionLocal()
    admin_user = db.query(User).filter(User.email == settings.ADMIN_EMAIL).first()
    if not admin_user:
        user = User(
            email=settings.ADMIN_EMAIL,
            password_hash=get_password_hash(settings.ADMIN_PASSWORD),
            role=UserRole.ADMIN,
            is_active=True
        )
        db.add(user)
        db.commit()
    db.close()
    yield

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r".*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

APP_SECRET_KEY = getattr(settings, "APP_SECRET_KEY", "SERVIZ_APP_PROD_SECRET_KEY_2026")

@app.middleware("http")
async def verify_app_secret(request: Request, call_next):
    # Allow OPTIONS preflight, root, and documentation paths
    if request.method == "OPTIONS" or request.url.path in ["/", "/docs", "/redoc", f"{settings.API_V1_STR}/openapi.json"]:
        return await call_next(request)

    # Check X-App-Secret header sent exclusively by our app & web client
    app_secret = request.headers.get("X-App-Secret")
    if app_secret == APP_SECRET_KEY:
        return await call_next(request)

    # Allow authenticated sessions with Bearer token
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return await call_next(request)

    # Allow public catalog browsing and Google OAuth browser redirects
    if (
        request.url.path.startswith(f"{settings.API_V1_STR}/catalog")
        or request.url.path.startswith(f"{settings.API_V1_STR}/auth/google/")
    ):
        return await call_next(request)

    # Block unauthorized third party bots/scripts
    return JSONResponse(
        status_code=403,
        content={"detail": "Forbidden: missing or invalid client credentials"},
    )

app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(partner.router, prefix=f"{settings.API_V1_STR}/partner", tags=["partner"])
app.include_router(services.router, prefix=f"{settings.API_V1_STR}/services", tags=["services"])
app.include_router(deals.router, prefix=f"{settings.API_V1_STR}/deals", tags=["deals"])
app.include_router(search.router, prefix=f"{settings.API_V1_STR}/search", tags=["search"])
app.include_router(admin.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"])
app.include_router(catalog.router, prefix=f"{settings.API_V1_STR}/catalog", tags=["catalog"])
app.include_router(contact.router, prefix=f"{settings.API_V1_STR}/contact", tags=["contact"])
app.include_router(ads.router, prefix=f"{settings.API_V1_STR}/ads", tags=["ads"])

@app.get("/")
def root():
    return {"message": "Welcome to Dubai Services & Deals Platform API"}
