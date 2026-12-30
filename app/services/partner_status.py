from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from app.models.partner import PartnerProfile, PartnerStatus


def utc_now_naive() -> datetime:
    """Return current UTC time as a naive datetime for consistent DB comparison."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def is_partner_effectively_verified(partner: Optional[PartnerProfile]) -> bool:
    """Return True if partner is VERIFIED or has a timed SUSPENDED status whose deadline passed."""
    if not partner:
        return False
    if partner.status == PartnerStatus.VERIFIED:
        return True
    if partner.status == PartnerStatus.SUSPENDED and partner.suspended_until is not None:
        return _as_naive_utc(partner.suspended_until) <= utc_now_naive()
    return False


def active_verified_partner_filter():
    """SQLAlchemy filter matching verified partners and partners whose timed suspension has expired."""
    now = utc_now_naive()
    return or_(
        PartnerProfile.status == PartnerStatus.VERIFIED,
        and_(
            PartnerProfile.status == PartnerStatus.SUSPENDED,
            PartnerProfile.suspended_until.isnot(None),
            PartnerProfile.suspended_until <= now,
        ),
    )


def sync_partner_suspension(db: Session, partner: Optional[PartnerProfile] = None) -> None:
    """Reactivate timed suspensions that have expired (single partner or all expired rows)."""
    now = utc_now_naive()
    if partner is not None:
        if partner.status == PartnerStatus.SUSPENDED and partner.suspended_until is not None:
            if _as_naive_utc(partner.suspended_until) <= now:
                partner.status = PartnerStatus.VERIFIED
                partner.is_verified = True
                partner.suspended_until = None
                db.commit()
                db.refresh(partner)
        return

    expired = db.query(PartnerProfile).filter(
        PartnerProfile.status == PartnerStatus.SUSPENDED,
        PartnerProfile.suspended_until.isnot(None),
        PartnerProfile.suspended_until <= now,
    ).all()
    if expired:
        for p in expired:
            p.status = PartnerStatus.VERIFIED
            p.is_verified = True
            p.suspended_until = None
        db.commit()
