import time
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status, Response
from sqlalchemy.orm import Session
from app.api.dependencies import get_db, get_current_active_admin
from app.models.ads import AdConfig
from app.schemas.ads import AdConfigResponse, AdConfigUpdate

router = APIRouter()

_ADS_CACHE = None
_ADS_TIMESTAMP = 0
_ADS_TTL = 300  # 5 minutes

@router.get("/", response_model=List[AdConfigResponse])
def get_ads(response: Response, db: Session = Depends(get_db)):
    """
    Get all ad configurations.
    """
    start = time.perf_counter()
    global _ADS_CACHE, _ADS_TIMESTAMP
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"

    if _ADS_CACHE is not None and (time.time() - _ADS_TIMESTAMP < _ADS_TTL):
        dur = (time.perf_counter() - start) * 1000
        response.headers["Server-Timing"] = f"cache;desc=\"Cache hit\", total;dur={dur:.2f};desc=\"Total Server Time\""
        return _ADS_CACHE

    ads = [AdConfigResponse.model_validate(ad) for ad in db.query(AdConfig).all()]
    _ADS_CACHE = ads
    _ADS_TIMESTAMP = time.time()
    dur = (time.perf_counter() - start) * 1000
    response.headers["Server-Timing"] = f"cache;desc=\"Cache miss\", total;dur={dur:.2f};desc=\"Total Server Time\""
    return ads

@router.patch("/{position}", response_model=AdConfigResponse)
def update_ad(
    position: str,
    ad_in: AdConfigUpdate,
    db: Session = Depends(get_db),
    current_admin = Depends(get_current_active_admin)
):
    """
    Update an ad configuration by position (e.g. 'add1', 'add2').
    """
    global _ADS_CACHE
    _ADS_CACHE = None  # Invalidate cache

    ad = db.query(AdConfig).filter(AdConfig.position == position).first()
    
    if not ad:
        # Create it if it doesn't exist
        ad = AdConfig(position=position)
        db.add(ad)
        db.commit()
        db.refresh(ad)

    if ad_in.image_url is not None:
        ad.image_url = ad_in.image_url
    if ad_in.redirect_url is not None:
        ad.redirect_url = ad_in.redirect_url
    if ad_in.is_active is not None:
        ad.is_active = ad_in.is_active

    db.commit()
    db.refresh(ad)
    return ad

