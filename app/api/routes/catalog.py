import time
from typing import List, Optional
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.api.dependencies import get_db
from app.models.catalog import Emirate, City, Category
from app.schemas.catalog import Emirate as EmirateSchema, City as CitySchema, Category as CategorySchema

router = APIRouter()

_CACHE = {}
_TTL = 600  # 10 minutes TTL

def get_cached(key: str):
    if key in _CACHE:
        val, timestamp = _CACHE[key]
        if time.time() - timestamp < _TTL:
            return val
    return None

def set_cached(key: str, val):
    _CACHE[key] = (val, time.time())

@router.get("/emirates", response_model=List[EmirateSchema])
def list_emirates(include_hidden: bool = False, db: Session = Depends(get_db)):
    cache_key = f"emirates:{include_hidden}"
    cached = get_cached(cache_key)
    if cached is not None:
        return cached

    query = db.query(Emirate)
    if not include_hidden:
        query = query.filter(Emirate.is_visible == True)
    results = query.all()
    set_cached(cache_key, results)
    return results

@router.get("/cities", response_model=List[CitySchema])
def list_cities(emirate_id: Optional[int] = None, db: Session = Depends(get_db)):
    cache_key = f"cities:{emirate_id}"
    cached = get_cached(cache_key)
    if cached is not None:
        return cached

    query = db.query(City)
    if emirate_id:
        query = query.filter(City.emirate_id == emirate_id)
    results = query.all()
    set_cached(cache_key, results)
    return results

@router.get("/services", response_model=List[CategorySchema])
def list_categories(db: Session = Depends(get_db)):
    cache_key = "categories"
    cached = get_cached(cache_key)
    if cached is not None:
        return cached

    results = db.query(Category).all()
    set_cached(cache_key, results)
    return results

