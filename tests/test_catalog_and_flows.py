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
from app.api.routes.catalog import invalidate_catalog_cache
from app.models.user import User, UserRole
from app.models.partner import PartnerProfile, PartnerStatus
from app.core.security import get_password_hash, create_access_token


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
    invalidate_catalog_cache()
    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    invalidate_catalog_cache()


def create_user_and_token(db, email: str, role: UserRole):
    user = User(
        email=email,
        full_name=email.split("@")[0],
        password_hash=get_password_hash("password123"),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id)
    return user, {"Authorization": f"Bearer {token}"}


def test_catalog_cache_invalidates_immediately_on_admin_mutations():
    db = TestingSessionLocal()
    _, admin_headers = create_user_and_token(db, "admin@test.com", UserRole.ADMIN)
    db.close()

    client = TestClient(app)

    # Warm the catalog caches first
    res = client.get("/api/v1/catalog/services")
    assert res.status_code == 200
    assert res.json() == []
    assert "no-store" in res.headers.get("cache-control", "")

    res_em = client.get("/api/v1/catalog/emirates")
    assert res_em.status_code == 200
    assert res_em.json() == []

    res_city = client.get("/api/v1/catalog/cities")
    assert res_city.status_code == 200
    assert res_city.json() == []

    # Warm again (cache hit)
    res_hit = client.get("/api/v1/catalog/services")
    assert "Cache hit" in res_hit.headers.get("server-timing", "")

    # Admin adds a category -> must immediately appear on /catalog/services
    add_cat = client.post(
        "/api/v1/admin/categories",
        json={"name": "Pool Cleaning", "description": "Swimming pool maintenance"},
        headers=admin_headers,
    )
    assert add_cat.status_code == 200
    cat_id = add_cat.json()["id"]

    cats_after = client.get("/api/v1/catalog/services")
    assert cats_after.status_code == 200
    assert [c["name"] for c in cats_after.json()] == ["Pool Cleaning"]

    # Duplicate category returns 400 instead of 500
    dup_cat = client.post(
        "/api/v1/admin/categories",
        json={"name": "pool cleaning"},
        headers=admin_headers,
    )
    assert dup_cat.status_code == 400

    # Admin adds an emirate and a city -> must immediately appear
    add_em = client.post(
        "/api/v1/admin/emirates",
        json={"name": "Dubai"},
        headers=admin_headers,
    )
    assert add_em.status_code == 200
    em_id = add_em.json()["id"]

    ems_after = client.get("/api/v1/catalog/emirates")
    assert [e["name"] for e in ems_after.json()] == ["Dubai"]

    add_city = client.post(
        "/api/v1/admin/cities",
        json={"name": "Dubai Marina", "emirate_id": em_id},
        headers=admin_headers,
    )
    assert add_city.status_code == 200
    city_id = add_city.json()["id"]

    # Fetch cities twice to verify cached Pydantic schema does not fail with DetachedInstanceError
    cities_1 = client.get("/api/v1/catalog/cities")
    assert cities_1.status_code == 200
    assert cities_1.json()[0]["emirate"]["name"] == "Dubai"
    cities_2 = client.get("/api/v1/catalog/cities")
    assert cities_2.status_code == 200
    assert cities_2.json()[0]["emirate"]["name"] == "Dubai"

    # Toggle emirate visibility -> hidden from public, visible when include_hidden=true
    tog = client.put(f"/api/v1/admin/emirates/{em_id}/toggle-visibility", headers=admin_headers)
    assert tog.status_code == 200
    assert tog.json()["is_visible"] is False
    assert client.get("/api/v1/catalog/emirates").json() == []
    assert len(client.get("/api/v1/catalog/emirates?include_hidden=true").json()) == 1

    # Delete city & category -> immediately gone
    assert client.delete(f"/api/v1/admin/cities/{city_id}", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/catalog/cities").json() == []

    assert client.delete(f"/api/v1/admin/categories/{cat_id}", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/catalog/services").json() == []


def test_partner_service_and_deal_visible_in_search_and_deals():
    db = TestingSessionLocal()
    _, admin_headers = create_user_and_token(db, "admin@test.com", UserRole.ADMIN)
    _, user_headers = create_user_and_token(db, "viewer@test.com", UserRole.USER)
    partner_user, partner_headers = create_user_and_token(db, "partner@test.com", UserRole.PARTNER)
    partner_profile = PartnerProfile(
        user_id=partner_user.id,
        first_name="Ali",
        last_name="Hassan",
        phone="501234567",
        emirate="Dubai",
        city="Dubai Marina",
        emirate_id_number="784-1990-1234567-1",
        business_name="Aqua Care LLC",
        emirates_id_url="https://example.com/id.png",
        is_verified=True,
        status=PartnerStatus.VERIFIED,
    )
    db.add(partner_profile)
    db.commit()
    db.close()

    client = TestClient(app)

    # Admin adds catalog items
    cat = client.post("/api/v1/admin/categories", json={"name": "Pool Cleaning"}, headers=admin_headers).json()
    em = client.post("/api/v1/admin/emirates", json={"name": "Dubai"}, headers=admin_headers).json()
    city = client.post("/api/v1/admin/cities", json={"name": "Dubai Marina", "emirate_id": em["id"]}, headers=admin_headers).json()

    # Partner sees newly added category in /catalog/services
    partner_cats = client.get("/api/v1/catalog/services", headers=partner_headers).json()
    assert any(c["id"] == cat["id"] and c["name"] == "Pool Cleaning" for c in partner_cats)

    # Invalid category_id returns 400
    bad_svc = client.post(
        "/api/v1/partner/services",
        json={
            "category_id": 9999,
            "city_id": city["id"],
            "title": "Bad Cat",
            "description": "Test",
            "images": ["https://example.com/img.png"],
        },
        headers=partner_headers,
    )
    assert bad_svc.status_code == 400

    # Partner creates service & deal under the new catalog category
    svc_res = client.post(
        "/api/v1/partner/services",
        json={
            "category_id": cat["id"],
            "city_id": city["id"],
            "title": "Aqua Care Experts",
            "description": "Complete villa maintenance",
            "images": ["https://example.com/img.png"],
        },
        headers=partner_headers,
    )
    assert svc_res.status_code == 200
    svc_id = svc_res.json()["id"]

    deal_res = client.post(
        "/api/v1/partner/deals",
        json={
            "category_id": cat["id"],
            "city_id": city["id"],
            "title": "Summer Villa Offer",
            "description": "Full maintenance package",
            "images": ["https://example.com/deal.png"],
            "discount_desc": "30% OFF",
            "expiry_date": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        },
        headers=partner_headers,
    )
    assert deal_res.status_code == 200

    app_headers = {"X-App-Secret": "SERVIZ_APP_PROD_SECRET_KEY_2026"}
    active_deal_id = deal_res.json()["id"]

    # Public routes require X-App-Secret when unauthenticated, while /catalog/* stays open
    assert client.get("/api/v1/search/").status_code == 403
    assert client.get("/api/v1/deals/").status_code == 403
    assert client.get("/api/v1/catalog/services").status_code == 200

    # Even with X-App-Secret, unauthenticated users cannot search or view services/deals (401)
    assert client.get("/api/v1/search/", headers=app_headers).status_code == 401
    assert client.get("/api/v1/services/", headers=app_headers).status_code == 401
    assert client.get(f"/api/v1/services/{svc_id}", headers=app_headers).status_code == 401
    assert client.get("/api/v1/deals/", headers=app_headers).status_code == 401
    assert client.get(f"/api/v1/deals/{active_deal_id}", headers=app_headers).status_code == 401

    # Search by category_id AND by q=category_name both find the service (logged-in user)
    by_cat = client.get(f"/api/v1/search/?category_id={cat['id']}", headers=user_headers)
    assert by_cat.status_code == 200
    assert by_cat.json()["total"] == 1
    assert by_cat.json()["items"][0]["title"] == "Aqua Care Experts"

    by_q = client.get("/api/v1/search/?q=Pool Cleaning", headers=user_headers)
    assert by_q.status_code == 200
    assert by_q.json()["total"] == 1

    # Deals by category_id AND by q=category_name both find the deal (logged-in user)
    deals_cat = client.get(f"/api/v1/deals/?category_id={cat['id']}", headers=user_headers)
    assert deals_cat.status_code == 200
    assert deals_cat.json()["total"] == 1
    assert deals_cat.json()["items"][0]["title"] == "Summer Villa Offer"

    deals_q = client.get("/api/v1/deals/?q=Pool Cleaning", headers=user_headers)
    assert deals_q.status_code == 200
    assert deals_q.json()["total"] == 1

    # Admin can update/delete service without NoneType profile crash
    admin_upd = client.put(
        f"/api/v1/services/{svc_id}",
        json={"title": "Aqua Care Pro"},
        headers=admin_headers,
    )
    assert admin_upd.status_code == 200
    assert admin_upd.json()["title"] == "Aqua Care Pro"

    # Expired deals are excluded from GET /deals/ and GET /deals/{id} for normal users
    expired_deal_res = client.post(
        "/api/v1/partner/deals",
        json={
            "category_id": cat["id"],
            "city_id": city["id"],
            "title": "Expired Offer",
            "description": "Already ended",
            "images": ["https://example.com/expired.png"],
            "discount_desc": "10% OFF",
            "expiry_date": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        },
        headers=partner_headers,
    )
    assert expired_deal_res.status_code == 200
    expired_deal_id = expired_deal_res.json()["id"]

    deals_after_expired = client.get("/api/v1/deals/", headers=user_headers)
    assert deals_after_expired.status_code == 200
    assert deals_after_expired.json()["total"] == 1
    assert client.get(f"/api/v1/deals/{expired_deal_id}", headers=user_headers).status_code == 404
    assert client.get(f"/api/v1/deals/{expired_deal_id}", headers=partner_headers).status_code == 200

    # Inactive service is hidden from GET /services/{id} for normal users
    assert client.put(
        f"/api/v1/services/{svc_id}",
        json={"is_active": False},
        headers=partner_headers,
    ).status_code == 200
    assert client.get(f"/api/v1/services/{svc_id}", headers=user_headers).status_code == 404
    assert client.get(f"/api/v1/services/{svc_id}", headers=partner_headers).status_code == 200
    assert client.put(
        f"/api/v1/services/{svc_id}",
        json={"is_active": True},
        headers=partner_headers,
    ).status_code == 200

    # Suspended partner's listings are hidden, and timed suspension auto-expires
    from app.api.dependencies import get_db as dep_get_db
    from app.models.partner import PartnerProfile as PartnerProfileModel, PartnerStatus as PartnerStatusEnum
    from app.models.user import User as UserModel
    from app.services.partner_status import utc_now_naive
    from app.utils.email import send_otp_email
    import os
    import tempfile

    session = next(app.dependency_overrides[dep_get_db]())
    try:
        p_obj = session.query(PartnerProfileModel).first()
        partner_id = p_obj.id
        partner_user_id = p_obj.user_id
    finally:
        session.close()

    susp_res = client.patch(f"/api/v1/admin/suspend/{partner_id}?hours=2", headers=admin_headers)
    assert susp_res.status_code == 200
    assert client.get(f"/api/v1/services/{svc_id}", headers=user_headers).status_code == 404
    assert client.get(f"/api/v1/deals/{active_deal_id}", headers=user_headers).status_code == 404

    # Simulate expiry of timed suspension
    session = next(app.dependency_overrides[dep_get_db]())
    try:
        p_obj = session.query(PartnerProfileModel).filter(PartnerProfileModel.id == partner_id).first()
        p_obj.suspended_until = utc_now_naive() - timedelta(minutes=5)
        session.commit()
    finally:
        session.close()

    prof_res = client.get("/api/v1/partner/profile", headers=partner_headers)
    assert prof_res.status_code == 200
    assert prof_res.json()["status"] == PartnerStatusEnum.VERIFIED.value
    assert prof_res.json()["is_verified"] is True
    assert client.get(f"/api/v1/services/{svc_id}", headers=user_headers).status_code == 200
    assert client.get(f"/api/v1/deals/{active_deal_id}", headers=user_headers).status_code == 200

    # send_otp_email must not create otp_debug.txt
    prev_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmpdir:
        os.chdir(tmpdir)
        try:
            send_otp_email("admin@example.com", "123456")
            assert not os.path.exists(os.path.join(tmpdir, "otp_debug.txt"))
        finally:
            os.chdir(prev_cwd)

    # Banned user's existing JWT is immediately rejected with 403
    session = next(app.dependency_overrides[dep_get_db]())
    try:
        u_obj = session.query(UserModel).filter(UserModel.id == partner_user_id).first()
        u_obj.is_banned = True
        session.commit()
    finally:
        session.close()

    assert client.get("/api/v1/auth/me", headers=partner_headers).status_code == 403
