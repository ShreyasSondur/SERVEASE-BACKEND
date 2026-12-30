import time
from typing import List, Optional
from fastapi import APIRouter, Depends, Request, Response, BackgroundTasks
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload
from app.api.dependencies import get_db, get_current_user_optional
from app.db.session import SessionLocal
from app.models.user import User, UserRole
from app.models.business import Service
from app.models.catalog import City, Category
from app.models.partner import PartnerProfile, PartnerStatus
from app.schemas.business import Service as ServiceSchema, PaginatedServiceResponse
from app.models.analytics import SearchHistory
from app.services.partner_status import active_verified_partner_filter
from datetime import datetime, timezone

router = APIRouter()

def log_search_background(
    user_id: Optional[int],
    user_role: Optional[str],
    username: Optional[str],
    email: Optional[str],
    phone: Optional[str],
    emirate_id: Optional[int],
    city_id: Optional[int],
    category_id: Optional[int],
    search_query: Optional[str]
):
    db = SessionLocal()
    try:
        search_log = SearchHistory(
            user_id=user_id,
            user_role=user_role,
            username=username,
            email=email,
            phone=phone,
            emirate_id=emirate_id,
            city_id=city_id,
            category_id=category_id,
            search_query=search_query
        )
        db.add(search_log)
        db.commit()
    except Exception as e:
        db.rollback()
    finally:
        db.close()

@router.get("/", response_model=PaginatedServiceResponse)
def search_services(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    emirate_id: Optional[int] = None,
    city_id: Optional[int] = None,
    category_id: Optional[int] = None,
    q: Optional[str] = None,
    sort: Optional[str] = None,
    page: int = 1,
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    start_total = time.perf_counter()

    query = db.query(Service).options(
        joinedload(Service.city).joinedload(City.emirate),
        joinedload(Service.category),
        joinedload(Service.partner).joinedload(PartnerProfile.user)
    ).join(PartnerProfile).filter(
        Service.is_active == True, 
        Service.is_deleted == False,
        active_verified_partner_filter()
    )
    
    if city_id:
        query = query.filter(Service.city_id == city_id)
    if emirate_id:
        query = query.join(City, Service.city_id == City.id).filter(City.emirate_id == emirate_id)
    if category_id:
        query = query.filter(Service.category_id == category_id)
    if q:
        q_clean = q.strip()
        if q_clean:
            query = query.join(Category, Service.category_id == Category.id).filter(
                or_(
                    Service.title.ilike(f"%{q_clean}%"),
                    Service.description.ilike(f"%{q_clean}%"),
                    Category.name.ilike(f"%{q_clean}%"),
                )
            )

    if sort == "alpha_asc":
        query = query.order_by(Service.title.asc())
    elif sort == "alpha_desc":
        query = query.order_by(Service.title.desc())
    elif sort == "oldest":
        query = query.order_by(Service.created_at.asc())
    else:
        query = query.order_by(Service.created_at.desc())

    # Log the search in search history asynchronously (skip admins)
    if not current_user or current_user.role != UserRole.ADMIN:
        role_val = current_user.role.value if (current_user and hasattr(current_user.role, 'value')) else (str(current_user.role) if current_user else None)
        background_tasks.add_task(
            log_search_background,
            user_id=current_user.id if current_user else None,
            user_role=role_val,
            username=current_user.full_name if current_user else None,
            email=current_user.email if current_user else None,
            phone=current_user.phone_number if current_user else None,
            emirate_id=emirate_id,
            city_id=city_id,
            category_id=category_id,
            search_query=q
        )
        
    start_count = time.perf_counter()
    total = query.count()
    count_ms = (time.perf_counter() - start_count) * 1000

    start_query = time.perf_counter()
    services = query.offset((page - 1) * limit).limit(limit).all()
    db_query_ms = (time.perf_counter() - start_query) * 1000

    start_ser = time.perf_counter()
    results = [ServiceSchema.model_validate(s) for s in services]
    if not current_user:
        for s in results:
            if s.partner:
                s.partner.phone = "HIDDEN_LOGIN_REQUIRED"
                s.partner.email = "HIDDEN_LOGIN_REQUIRED"
    serialize_ms = (time.perf_counter() - start_ser) * 1000

    total_ms = (time.perf_counter() - start_total) * 1000

    response.headers["Server-Timing"] = (
        f"db_query;dur={db_query_ms:.1f};desc=\"DB Query\", "
        f"count;dur={count_ms:.1f};desc=\"Count Query\", "
        f"serialize;dur={serialize_ms:.1f};desc=\"Serialization\", "
        f"total;dur={total_ms:.1f};desc=\"Total Server Time\""
    )

    return {"items": results, "total": total}


