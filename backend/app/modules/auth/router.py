"""Auth & enterprise tenant management routes (B-line owned)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.bootstrap import ensure_demo_session_target
from backend.app.core.config import get_settings
from backend.app.core.database import get_db
from backend.app.core.models import GeoProject, Membership, Organization, User
from backend.app.core.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class MemberCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    full_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern="^(org_admin|operator|compliance_reviewer|viewer)$")
    allowed_project_ids: list[str] = Field(default_factory=list)


class MemberStatusRequest(BaseModel):
    is_active: bool


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误。")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号已被管理员停用。")

    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.is_active.is_(True))
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前无可用的企业席位。")

    org = db.get(Organization, membership.org_id)
    if org is None or org.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="企业空间已停用。")

    token = create_access_token(user_id=user.id, org_id=org.id, role=membership.role)
    record_audit(
        db,
        org_id=org.id,
        actor_user_id=user.id,
        action="auth.login",
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": membership.role,
        },
        "organization": _org_summary(db, org),
    }


@router.post("/share-guest")
def share_guest_login(db: Session = Depends(get_db)) -> dict:
    """Passwordless fictional demo login strictly restricted to APP_ENV=share_preview."""
    if get_settings().app_env != "share_preview":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    user = db.scalar(select(User).where(User.email == "admin@demo-clinic.local", User.is_active.is_(True)))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="演示账号未初始化。")
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.is_active.is_(True))
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="演示席位不可用。")
    org = db.get(Organization, membership.org_id)
    if org is None or org.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="演示空间不可用。")

    token = create_access_token(user_id=user.id, org_id=org.id, role=membership.role)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": membership.role,
        },
        "organization": _org_summary(db, org),
    }


@router.post("/dev-session")
def dev_auto_login(db: Session = Depends(get_db)) -> dict:
    """Passwordless local development session strictly restricted to APP_ENV=development & DEV_AUTO_LOGIN=true."""
    settings = get_settings()
    if settings.app_env != "development" or not settings.dev_auto_login:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    user, membership, org = ensure_demo_session_target(db)
    token = create_access_token(user_id=user.id, org_id=org.id, role=membership.role)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": membership.role,
        },
        "organization": _org_summary(db, org),
    }


@router.get("/me")
def me(current: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    org = db.get(Organization, current.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="所属企业空间不存在或不可用。")
    return {
        "user": {
            "user_id": current.user_id,
            "email": current.email,
            "full_name": current.full_name,
            "role": current.role,
            "allowed_project_ids": list(current.allowed_project_ids),
        },
        "organization": _org_summary(db, org),
    }


@router.get("/members")
def list_members(
    current: CurrentUser = Depends(require_roles("org_admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.org_id == current.org_id)
        .order_by(Membership.created_at.asc())
    ).all()
    return [
        {
            "membership_id": mem.id,
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": mem.role,
            "is_active": mem.is_active and user.is_active,
            "allowed_project_ids": mem.allowed_project_ids,
        }
        for mem, user in rows
    ]


@router.post("/members", status_code=status.HTTP_201_CREATED)
def create_member(
    payload: MemberCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin")),
    db: Session = Depends(get_db),
) -> dict:
    org = db.get(Organization, current.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="所属企业空间不存在或不可用。")
    active_seats = db.scalar(
        select(func.count(Membership.id)).where(
            Membership.org_id == current.org_id, Membership.is_active.is_(True)
        )
    ) or 0
    if active_seats >= org.max_seats:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="已达到当前企业套餐席位上限。")

    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该邮箱账号已存在。")

    cleaned_project_ids = list(dict.fromkeys(pid.strip() for pid in payload.allowed_project_ids if pid and pid.strip()))
    explicit_project_ids = [pid for pid in cleaned_project_ids if pid != "*"]
    if explicit_project_ids:
        owned_ids = set(
            db.scalars(
                select(GeoProject.id).where(
                    GeoProject.org_id == current.org_id,
                    GeoProject.id.in_(explicit_project_ids),
                )
            ).all()
        )
        invalid_ids = [pid for pid in explicit_project_ids if pid not in owned_ids]
        if invalid_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"allowed_project_ids 包含不属于当前企业的院区项目 ID：{', '.join(invalid_ids[:3])}",
            )

    user = User(email=email, full_name=payload.full_name.strip(), password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    mem = Membership(
        org_id=current.org_id,
        user_id=user.id,
        role=payload.role,
        allowed_project_ids=cleaned_project_ids,
    )
    db.add(mem)
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="member.created",
        target_type="membership",
        target_id=mem.id,
        detail={"email": email, "role": payload.role},
    )
    db.commit()
    return {
        "membership_id": mem.id,
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": mem.role,
        "is_active": True,
    }


@router.patch("/members/{membership_id}/status")
def update_member_status(
    membership_id: str,
    payload: MemberStatusRequest,
    current: CurrentUser = Depends(require_roles("org_admin")),
    db: Session = Depends(get_db),
) -> dict:
    mem = db.scalar(
        select(Membership).where(Membership.id == membership_id, Membership.org_id == current.org_id)
    )
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应企业成员。")
    if mem.user_id == current.user_id and not payload.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能停用当前正在登录的管理员账号。")

    mem.is_active = payload.is_active
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="member.status_updated",
        target_type="membership",
        target_id=mem.id,
        detail={"is_active": payload.is_active},
    )
    db.commit()
    return {"membership_id": mem.id, "is_active": mem.is_active}


def _org_summary(db: Session, org: Organization) -> dict:
    active_seats = db.scalar(
        select(func.count(Membership.id)).where(Membership.org_id == org.id, Membership.is_active.is_(True))
    ) or 0
    return {
        "id": org.id,
        "name": org.name,
        "industry": org.industry,
        "plan_tier": org.plan_tier,
        "max_seats": org.max_seats,
        "active_seats": active_seats,
        "monthly_probe_quota": org.monthly_probe_quota,
        "monthly_probe_used": org.monthly_probe_used,
        "monthly_token_quota": org.monthly_token_quota,
        "monthly_token_used": org.monthly_token_used,
    }
