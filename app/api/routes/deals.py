from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload
from app.api.dependencies import get_db, get_current_active_partner, get_current_user_optional
from app.models.user import User, UserRole
from app.models.partner import PartnerProfile, PartnerStatus
from app.models.business import Deal, Service
from app.models.catalog import City, Category
from app.schemas.business import Deal as DealSchema, DealCreate, DealUpdate, PaginatedDealResponse
from app.services.partner_status import (
    active_verified_partner_filter,
    is_partner_effectively_verified,
    sync_partner_suspension,
    utc_now_naive,
)

router = APIRouter()

@router.get("/", response_model=PaginatedDealResponse)
def list_deals(
    page: int = 1, 
    limit: int = 10,
    emirate_id: int | None = None,
    city_id: int | None = None,
    category_id: int | None = None,
    q: str | None = None,
    sort: str | None = None,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    # Join with PartnerProfile to ensure only verified partners' active, non-expired deals are shown
    now = utc_now_naive()
    query = db.query(Deal).options(
        joinedload(Deal.city).joinedload(City.emirate),
        joinedload(Deal.category),
        joinedload(Deal.partner).joinedload(PartnerProfile.user)
    ).join(PartnerProfile).filter(
        Deal.is_active == True,
        Deal.is_deleted == False,
        Deal.expiry_date >= now,
        active_verified_partner_filter()
    )

    if city_id:
        query = query.filter(Deal.city_id == city_id)
    if emirate_id:
        query = query.join(City, Deal.city_id == City.id).filter(City.emirate_id == emirate_id)
    if category_id:
        query = query.filter(Deal.category_id == category_id)
    if q:
        q_clean = q.strip()
        if q_clean:
            query = query.join(Category, Deal.category_id == Category.id).filter(
                or_(
                    Deal.title.ilike(f"%{q_clean}%"),
                    Deal.description.ilike(f"%{q_clean}%"),
                    Category.name.ilike(f"%{q_clean}%"),
                )
            )

    if sort == "alpha_asc":
        query = query.order_by(Deal.title.asc())
    elif sort == "alpha_desc":
        query = query.order_by(Deal.title.desc())
    elif sort == "oldest":
        query = query.order_by(Deal.created_at.asc())
    else:
        query = query.order_by(Deal.created_at.desc())

    # Log the search in search history (skip admins)
    if not current_user or current_user.role != UserRole.ADMIN:
        from app.models.analytics import SearchHistory
        search_log = SearchHistory(
            user_id=current_user.id if current_user else None,
            user_role=current_user.role.value if (current_user and hasattr(current_user.role, 'value')) else (str(current_user.role) if current_user else None),
            username=current_user.full_name if current_user else None,
            email=current_user.email if current_user else None,
            phone=current_user.phone_number if current_user else None,
            emirate_id=emirate_id,
            city_id=city_id,
            category_id=category_id,
            search_query=q
        )
        db.add(search_log)
        db.commit()

    total = query.count()
    deals = query.offset((page - 1) * limit).limit(limit).all()
    results = [DealSchema.model_validate(d) for d in deals]
    if not current_user:
        for d in results:
            if d.partner:
                d.partner.phone = "HIDDEN_LOGIN_REQUIRED"
                d.partner.email = "HIDDEN_LOGIN_REQUIRED"
    return {"items": results, "total": total}

@router.post("/", response_model=DealSchema)
def create_deal(
    deal_in: DealCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_partner),
):
    profile = db.query(PartnerProfile).filter(PartnerProfile.user_id == current_user.id).first()
    if profile:
        sync_partner_suspension(db, profile)
    if not profile or profile.status != PartnerStatus.VERIFIED:
        raise HTTPException(status_code=403, detail="Only verified partners can create deals.")
    
    current_deals_count = db.query(Deal).filter(Deal.partner_id == profile.id, Deal.is_deleted == False).count()
    if current_deals_count >= profile.deals_limit:
        raise HTTPException(status_code=400, detail=f"Deal limit of {profile.deals_limit} reached.")

    if not db.query(Category).filter(Category.id == deal_in.category_id).first():
        raise HTTPException(status_code=400, detail="Selected service category does not exist.")
    if not db.query(City).filter(City.id == deal_in.city_id).first():
        raise HTTPException(status_code=400, detail="Selected area does not exist.")
        
    deal = Deal(
        partner_id=profile.id,
        category_id=deal_in.category_id,
        city_id=deal_in.city_id,
        title=deal_in.title,
        description=deal_in.description,
        images=deal_in.images,
        discount_desc=deal_in.discount_desc,
        expiry_date=deal_in.expiry_date,
    )
    db.add(deal)
    db.commit()
    db.refresh(deal)
    return deal

@router.put("/{deal_id}", response_model=DealSchema)
def update_deal(
    deal_id: int,
    deal_in: DealUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_partner),
):
    profile = db.query(PartnerProfile).filter(PartnerProfile.user_id == current_user.id).first()
    if profile:
        sync_partner_suspension(db, profile)
    deal = db.query(Deal).filter(Deal.id == deal_id, Deal.is_deleted == False).first()
    
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found.")
    if current_user.role != UserRole.ADMIN and (not profile or deal.partner_id != profile.id):
        raise HTTPException(status_code=403, detail="Not enough privileges to update this deal.")
    if profile and profile.status in [PartnerStatus.SUSPENDED, PartnerStatus.BANNED]:
        raise HTTPException(status_code=403, detail="Suspended or banned partners cannot modify deals.")
        
    update_data = deal_in.model_dump(exclude_unset=True)
    if "category_id" in update_data and not db.query(Category).filter(Category.id == update_data["category_id"]).first():
        raise HTTPException(status_code=400, detail="Selected service category does not exist.")
    if "city_id" in update_data and not db.query(City).filter(City.id == update_data["city_id"]).first():
        raise HTTPException(status_code=400, detail="Selected area does not exist.")

    for field, value in update_data.items():
        setattr(deal, field, value)
        
    db.commit()
    db.refresh(deal)
    return deal

@router.delete("/{deal_id}", response_model=dict)
def delete_deal(
    deal_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_partner),
):
    profile = db.query(PartnerProfile).filter(PartnerProfile.user_id == current_user.id).first()
    if profile:
        sync_partner_suspension(db, profile)
    deal = db.query(Deal).filter(Deal.id == deal_id, Deal.is_deleted == False).first()
    
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found.")
    if current_user.role != UserRole.ADMIN and (not profile or deal.partner_id != profile.id):
        raise HTTPException(status_code=403, detail="Not enough privileges to delete this deal.")
    if profile and profile.status in [PartnerStatus.SUSPENDED, PartnerStatus.BANNED]:
        raise HTTPException(status_code=403, detail="Suspended or banned partners cannot modify deals.")
        
    deal.is_deleted = True
    db.commit()
    return {"detail": "Deal deleted successfully."}

@router.get("/{deal_id}", response_model=DealSchema)
def get_deal(
    deal_id: int, 
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional)
):
    deal = db.query(Deal).options(
        joinedload(Deal.city).joinedload(City.emirate),
        joinedload(Deal.category),
        joinedload(Deal.partner).joinedload(PartnerProfile.user)
    ).filter(Deal.id == deal_id, Deal.is_deleted == False).first()
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found.")

    exp = deal.expiry_date.replace(tzinfo=None) if deal.expiry_date.tzinfo else deal.expiry_date
    is_public = (
        deal.is_active
        and is_partner_effectively_verified(deal.partner)
        and exp >= utc_now_naive()
    )
    if not is_public:
        is_privileged = current_user and (
            current_user.role in [UserRole.ADMIN, UserRole.MODERATOR]
            or (deal.partner and deal.partner.user_id == current_user.id)
        )
        if not is_privileged:
            raise HTTPException(status_code=404, detail="Deal not found.")
        
    result = DealSchema.model_validate(deal)
    if not current_user:
        if result.partner:
            result.partner.phone = "HIDDEN_LOGIN_REQUIRED"
            result.partner.email = "HIDDEN_LOGIN_REQUIRED"
    return result
