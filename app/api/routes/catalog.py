import time
from typing import List, Optional
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.api.dependencies import get_db
from app.models.catalog import Emirate, City, Category
from app.schemas.catalog import Emirate as EmirateSchema, City as CitySchema, Category as CategorySchema

router = APIRouter()

_CACHE = {}
_TTL = 3600  # 1 hour TTL in memory

def get_cached(key: str):
    if key in _CACHE:
        val, timestamp = _CACHE[key]
        if time.time() - timestamp < _TTL:
            return val
    return None

def set_cached(key: str, val):
    _CACHE[key] = (val, time.time())

def set_response_headers(response: Response, is_hit: bool, duration_ms: float):
    response.headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400"
    hit_str = "hit" if is_hit else "miss"
    response.headers["Server-Timing"] = f"cache;desc=\"Cache {hit_str}\", total;dur={duration_ms:.2f};desc=\"Total Server Time\""

@router.get("/emirates", response_model=List[EmirateSchema])
def list_emirates(response: Response, include_hidden: bool = False, db: Session = Depends(get_db)):
    start = time.perf_counter()
    cache_key = f"emirates:{include_hidden}"
    cached = get_cached(cache_key)
    if cached is not None:
        dur = (time.perf_counter() - start) * 1000
        set_response_headers(response, True, dur)
        return cached

    query = db.query(Emirate)
    if not include_hidden:
        query = query.filter(Emirate.is_visible == True)
    results = query.all()
    set_cached(cache_key, results)
    dur = (time.perf_counter() - start) * 1000
    set_response_headers(response, False, dur)
    return results

@router.get("/cities", response_model=List[CitySchema])
def list_cities(response: Response, emirate_id: Optional[int] = None, db: Session = Depends(get_db)):
    start = time.perf_counter()
    cache_key = f"cities:{emirate_id}"
    cached = get_cached(cache_key)
    if cached is not None:
        dur = (time.perf_counter() - start) * 1000
        set_response_headers(response, True, dur)
        return cached

    query = db.query(City)
    if emirate_id:
        query = query.filter(City.emirate_id == emirate_id)
    results = query.all()
    set_cached(cache_key, results)
    dur = (time.perf_counter() - start) * 1000
    set_response_headers(response, False, dur)
    return results

@router.get("/services", response_model=List[CategorySchema])
def list_categories(response: Response, db: Session = Depends(get_db)):
    start = time.perf_counter()
    cache_key = "categories"
    cached = get_cached(cache_key)
    if cached is not None:
        dur = (time.perf_counter() - start) * 1000
        set_response_headers(response, True, dur)
        return cached

    results = db.query(Category).all()
    set_cached(cache_key, results)
    dur = (time.perf_counter() - start) * 1000
    set_response_headers(response, False, dur)
    return results


