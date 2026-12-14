"""GEO medical clinic/project CRUD routes with strict tenant isolation (A-line owned)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import get_db
from backend.app.core.models import GeoProject
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.domain_packs.loader import list_domain_packs, load_domain_pack

router = APIRouter(prefix="/api/v1/geo", tags=["geo-projects"])


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="", max_length=64)
    clinic_name: str = Field(default="", max_length=120)
    brand_name: str = Field(min_length=1, max_length=80)
    brand_aliases: list[str] = Field(default_factory=list)
    doctor_names: list[str] = Field(default_factory=list)
    official_domains: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    domain_pack_id: str = Field(default="medical_aesthetics_cn", max_length=64)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=64)
    clinic_name: str | None = Field(default=None, max_length=120)
    brand_name: str | None = Field(default=None, min_length=1, max_length=80)
    brand_aliases: list[str] | None = None
    doctor_names: list[str] | None = None
    official_domains: list[str] | None = None
    competitors: list[str] | None = None
    status: Literal["active", "archived"] | None = None


def _serialize(project: GeoProject) -> dict:
    return {
        "id": project.id,
        "org_id": project.org_id,
        "name": project.name,
        "city": project.city,
        "clinic_name": project.clinic_name,
        "brand_name": project.brand_name,
        "brand_aliases": project.brand_aliases,
        "doctor_names": project.doctor_names,
        "official_domains": project.official_domains,
        "competitors": project.competitors,
        "domain_pack_id": project.domain_pack_id,
        "status": project.status,
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
    }


@router.get("/domain-packs")
def get_domain_packs(current: CurrentUser = Depends(get_current_user)) -> list[dict]:
    _ = current
    return list_domain_packs()


@router.get("/projects")
def list_projects(
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    projects = db.scalars(
        select(GeoProject)
        .where(GeoProject.org_id == current.org_id)
        .order_by(GeoProject.created_at.desc())
    ).all()
    return [_serialize(p) for p in projects if current.can_access_project(p.id)]


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    try:
        load_domain_pack(payload.domain_pack_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="指定的行业规则包不存在。") from exc

    project = GeoProject(
        org_id=current.org_id,
        name=payload.name.strip(),
        city=payload.city.strip(),
        clinic_name=payload.clinic_name.strip(),
        brand_name=payload.brand_name.strip(),
        brand_aliases=[x.strip() for x in payload.brand_aliases if x.strip()],
        doctor_names=[x.strip() for x in payload.doctor_names if x.strip()],
        official_domains=[x.strip().lower() for x in payload.official_domains if x.strip()],
        competitors=[x.strip() for x in payload.competitors if x.strip()],
        domain_pack_id=payload.domain_pack_id,
    )
    db.add(project)
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_project.created",
        target_type="geo_project",
        target_id=project.id,
        detail={"name": project.name, "city": project.city},
    )
    db.commit()
    db.refresh(project)
    return _serialize(project)


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return _serialize(project)


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    for field, value in payload.model_dump(exclude_none=True).items():
        if isinstance(value, str):
            setattr(project, field, value.strip())
        elif isinstance(value, list):
            cleaned = [x.strip().lower() if field == "official_domains" else x.strip() for x in value if x.strip()]
            setattr(project, field, cleaned)

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_project.updated",
        target_type="geo_project",
        target_id=project.id,
    )
    db.commit()
    db.refresh(project)
    return _serialize(project)
