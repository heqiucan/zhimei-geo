"""Authoritative medical-aesthetics knowledge base HTTP routes (A-line owned)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.knowledge import service
from backend.app.modules.knowledge.schemas import (
    KnowledgeExpiryCheckResponse,
    KnowledgeImportFileResponse,
    KnowledgeListResponse,
    KnowledgeMisstatementResponse,
    KnowledgeSourceCreateRequest,
    KnowledgeSourceItem,
    KnowledgeVersionCreateRequest,
    KnowledgeVersionItem,
    MachineReadableExportResponse,
)

router = APIRouter(prefix="/api/v1/kb", tags=["knowledge"])
MAX_IMPORT_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_RAW_TEXT_BYTES = 512 * 1024  # 512 KB pasted raw_text guard


def _parse_selected_indices(raw: str | None) -> list[int] | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("["):
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, list):
                return [int(x) for x in parsed]
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="selected_indices 格式无效。",
            ) from exc
    out: list[int] = []
    for part in cleaned.split(","):
        p = part.strip()
        if not p:
            continue
        if not p.isdigit():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="selected_indices 必须为逗号分隔的非负整数。",
            )
        out.append(int(p))
    return out


@router.get("/projects/{project_id}/sources", response_model=KnowledgeListResponse)
def list_sources(
    project_id: str,
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    expiry_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> KnowledgeListResponse:
    if expiry_status and expiry_status not in ("valid", "expiring_soon", "expired"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="expiry_status 仅支持 valid / expiring_soon / expired。",
        )
    return service.list_project_sources(
        db,
        current,
        project_id,
        category=category,
        status_filter=status_filter,
        expiry_status=expiry_status,
        q=q,
    )


@router.post(
    "/projects/{project_id}/sources",
    response_model=KnowledgeSourceItem,
    status_code=status.HTTP_201_CREATED,
)
def create_source(
    project_id: str,
    payload: KnowledgeSourceCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.create_source(db, current, project_id, payload)


@router.post(
    "/projects/{project_id}/sources/{source_id}/versions",
    response_model=KnowledgeSourceItem,
    status_code=status.HTTP_201_CREATED,
)
def create_source_version(
    project_id: str,
    source_id: str,
    payload: KnowledgeVersionCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.create_new_version(db, current, project_id, source_id, payload)


@router.get(
    "/projects/{project_id}/sources/{source_id}/versions",
    response_model=list[KnowledgeVersionItem],
)
def list_source_versions(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[KnowledgeVersionItem]:
    return service.list_source_versions(db, current, project_id, source_id)


@router.post(
    "/projects/{project_id}/sources/{source_id}/approve",
    response_model=KnowledgeSourceItem,
)
def approve_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.approve_current_version(db, current, project_id, source_id)


@router.post(
    "/projects/{project_id}/sources/{source_id}/revoke",
    response_model=KnowledgeSourceItem,
)
def revoke_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.revoke_current_version(db, current, project_id, source_id)


@router.delete("/projects/{project_id}/sources/{source_id}")
def archive_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> dict:
    return service.archive_source(db, current, project_id, source_id)


@router.get(
    "/projects/{project_id}/exports/machine-readable",
    response_model=MachineReadableExportResponse,
)
def export_machine_readable(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MachineReadableExportResponse:
    return service.export_machine_readable(db, current, project_id)


@router.post(
    "/projects/{project_id}/sources/import-file",
    response_model=KnowledgeImportFileResponse,
)
async def import_sources_file(
    project_id: str,
    file: UploadFile | None = File(default=None),
    raw_text: str | None = Form(default=None),
    dry_run: bool = Form(default=True),
    selected_indices: str | None = Form(default=None),
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeImportFileResponse:
    raw_bytes: bytes | None = None
    filename: str | None = None
    if file is not None and (file.filename or ""):
        filename = file.filename
        raw_bytes = await file.read()
        if len(raw_bytes) > MAX_IMPORT_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="上传文件超过 8MB 上限，请拆分后导入。",
            )
    if raw_text is not None and len(raw_text.encode("utf-8")) > MAX_RAW_TEXT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="粘贴文本超过 512KB 上限，请改用文件上传或拆分后导入。",
        )
    indices = _parse_selected_indices(selected_indices)
    return service.import_sources_file(
        db,
        current,
        project_id,
        filename=filename,
        raw_bytes=raw_bytes,
        raw_text=raw_text,
        dry_run=dry_run,
        selected_indices=indices,
    )


@router.get(
    "/projects/{project_id}/sources/{source_id}/misstatements",
    response_model=KnowledgeMisstatementResponse,
)
def list_source_misstatements(
    project_id: str,
    source_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> KnowledgeMisstatementResponse:
    return service.list_source_misstatements(
        db,
        current,
        project_id,
        source_id,
        limit=limit,
    )


@router.post(
    "/projects/{project_id}/expiry-check",
    response_model=KnowledgeExpiryCheckResponse,
)
def run_project_expiry_check(
    project_id: str,
    force: bool = Query(default=False),
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeExpiryCheckResponse:
    return service.run_project_expiry_check(db, current, project_id, force=force)
