"""
Organizations, Workspaces & Team RBAC Router — Phase 4.

Endpoints:
  GET  /api/v1/workspaces/orgs              — List organizations
  POST /api/v1/workspaces/orgs              — Create organization
  GET  /api/v1/workspaces                   — List workspaces accessible to user
  POST /api/v1/workspaces                   — Create isolated tenant workspace
  GET  /api/v1/workspaces/{id}/members      — List workspace team members & roles
  POST /api/v1/workspaces/{id}/invite       — Invite user by email with RBAC role
"""

import logging
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    OrganizationModel,
    UserModel,
    WorkspaceInvitationModel,
    WorkspaceMemberModel,
    WorkspaceModel,
)
from app.schemas import (
    OrganizationCreate,
    OrganizationResponse,
    WorkspaceCreate,
    WorkspaceInviteRequest,
    WorkspaceInviteResponse,
    WorkspaceMemberResponse,
    WorkspaceResponse,
)
from app.security.audit import record_audit_event
from app.security.auth import (
    ensure_default_workspace,
    get_current_user,
    get_current_user_optional,
    verify_workspace_access,
)
from app.observability.email import send_workspace_invitation, send_workspace_membership_notice

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.get("/orgs", response_model=List[OrganizationResponse])
def list_organizations(db: Session = Depends(get_db)):
    """List enterprise organizations."""
    return db.query(OrganizationModel).order_by(OrganizationModel.created_at.desc()).all()


@router.post("/orgs", response_model=OrganizationResponse, status_code=status.HTTP_201_CREATED)
def create_organization(
    payload: OrganizationCreate,
    request: Request,
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Create a new enterprise organization."""
    if user and user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required to create organizations.")
    existing = db.query(OrganizationModel).filter(OrganizationModel.slug == payload.slug).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Organization slug '{payload.slug}' already exists.")

    org = OrganizationModel(
        name=payload.name,
        slug=payload.slug,
        sso_provider=payload.sso_provider,
    )
    db.add(org)
    db.commit()
    db.refresh(org)

    record_audit_event(
        db,
        action="organization.create",
        resource_type="organization",
        resource_id=org.id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"name": org.name, "slug": org.slug},
        ip_address=request.client.host if request.client else None,
    )
    return org


@router.get("", response_model=List[WorkspaceResponse])
def list_workspaces(
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """List workspaces visible to the current user (or all in demo mode)."""
    ensure_default_workspace(db)
    if user is None or user.role == "admin":
        return db.query(WorkspaceModel).order_by(WorkspaceModel.created_at.asc()).all()

    member_ws_ids = [
        m.workspace_id
        for m in db.query(WorkspaceMemberModel).filter(WorkspaceMemberModel.user_id == user.id).all()
    ]
    if "default" not in member_ws_ids:
        member_ws_ids.append("default")
    return (
        db.query(WorkspaceModel)
        .filter(WorkspaceModel.id.in_(member_ws_ids))
        .order_by(WorkspaceModel.created_at.asc())
        .all()
    )


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    request: Request,
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Create a new isolated tenant workspace."""
    if user and user.role == "reader":
        raise HTTPException(status_code=403, detail="Readers cannot create workspaces.")

    existing = db.query(WorkspaceModel).filter(WorkspaceModel.slug == payload.slug).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Workspace slug '{payload.slug}' already exists.")

    ws = WorkspaceModel(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        organization_id=payload.organization_id,
    )
    db.add(ws)
    db.commit()
    db.refresh(ws)

    # Creator automatically becomes workspace admin
    if user:
        db.add(WorkspaceMemberModel(
            workspace_id=ws.id,
            user_id=user.id,
            role="admin",
            invited_by=user.id,
        ))
        db.commit()

    record_audit_event(
        db,
        action="workspace.create",
        resource_type="workspace",
        resource_id=ws.id,
        workspace_id=ws.id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"name": ws.name, "slug": ws.slug},
        ip_address=request.client.host if request.client else None,
    )
    return ws


@router.get("/{workspace_id}/members", response_model=List[WorkspaceMemberResponse])
def list_workspace_members(
    workspace_id: str,
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """List members and roles inside a workspace."""
    if user and user.role != "admin":
        has_access = (
            workspace_id == "default"
            or db.query(WorkspaceMemberModel)
            .filter(
                WorkspaceMemberModel.workspace_id == workspace_id,
                WorkspaceMemberModel.user_id == user.id,
            )
            .first()
            is not None
        )
        if not has_access:
            raise HTTPException(status_code=403, detail="Access denied to workspace members.")

    members = (
        db.query(WorkspaceMemberModel)
        .filter(WorkspaceMemberModel.workspace_id == workspace_id)
        .all()
    )
    result = []
    for m in members:
        u = db.query(UserModel).filter(UserModel.id == m.user_id).first()
        result.append(WorkspaceMemberResponse(
            id=m.id,
            workspace_id=m.workspace_id,
            user_id=m.user_id,
            role=m.role,
            user_email=u.email if u else None,
            user_name=u.full_name if u else None,
            created_at=m.created_at,
        ))
    return result


@router.post("/{workspace_id}/invite", response_model=WorkspaceInviteResponse, status_code=status.HTTP_201_CREATED)
def invite_member(
    workspace_id: str,
    payload: WorkspaceInviteRequest,
    request: Request,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add existing accounts or issue a hashed, expiring invitation for new accounts."""
    if user.role != "admin":
        # Check if user is workspace admin
        membership = (
            db.query(WorkspaceMemberModel)
            .filter(
                WorkspaceMemberModel.workspace_id == workspace_id,
                WorkspaceMemberModel.user_id == user.id,
                WorkspaceMemberModel.role == "admin",
            )
            .first()
        )
        if not membership:
            raise HTTPException(status_code=403, detail="Workspace admin role required to invite members.")

    ws = db.query(WorkspaceModel).filter(WorkspaceModel.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail=f"Workspace '{workspace_id}' not found.")

    email = payload.email
    target_user = db.query(UserModel).filter(UserModel.email == email).first()
    now = datetime.now(timezone.utc)

    if target_user:
        member = (
            db.query(WorkspaceMemberModel)
            .filter(
                WorkspaceMemberModel.workspace_id == workspace_id,
                WorkspaceMemberModel.user_id == target_user.id,
            )
            .first()
        )
        if member:
            member.role = payload.role
            invite_status = "role_updated"
            message = f"Updated {email} to the {payload.role} role."
        else:
            member = WorkspaceMemberModel(
                workspace_id=workspace_id,
                user_id=target_user.id,
                role=payload.role,
                invited_by=user.id,
            )
            db.add(member)
            invite_status = "member_added"
            message = f"Added {email} to this workspace as {payload.role}."
        db.commit()
        db.refresh(member)

        record_audit_event(
            db,
            action="workspace.member_invite",
            resource_type="workspace_member",
            resource_id=member.id,
            workspace_id=workspace_id,
            user_id=user.id,
            user_email=user.email,
            details={"invited_email": email, "assigned_role": payload.role},
            ip_address=request.client.host if request.client else None,
        )
        db.commit()
        email_delivery = send_workspace_membership_notice(email, ws.name, payload.role)
        if email_delivery == "sent":
            message += " Email notification sent."
        elif email_delivery == "failed":
            message += " Access was applied, but email delivery failed; contact the member directly."
        else:
            message += " No SMTP email service is configured."
        return WorkspaceInviteResponse(
            status=invite_status,
            email=email,
            role=payload.role,
            message=message,
            email_delivery=email_delivery,
        )

    # Invalidate previous outstanding links before issuing a fresh one.
    pending = (
        db.query(WorkspaceInvitationModel)
        .filter(
            WorkspaceInvitationModel.workspace_id == workspace_id,
            WorkspaceInvitationModel.email == email,
            WorkspaceInvitationModel.accepted_at.is_(None),
        )
        .all()
    )
    for old_invitation in pending:
        old_invitation.expires_at = now

    raw_token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(days=3)
    invitation = WorkspaceInvitationModel(
        workspace_id=workspace_id,
        email=email,
        role=payload.role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        invited_by=user.id,
        expires_at=expires_at,
    )
    db.add(invitation)
    db.commit()
    db.refresh(invitation)

    record_audit_event(
        db,
        action="workspace.member_invite",
        resource_type="workspace_invitation",
        resource_id=invitation.id,
        workspace_id=workspace_id,
        user_id=user.id,
        user_email=user.email,
        details={"invited_email": email, "assigned_role": payload.role},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()

    invitation_url = (
        f"{settings.FRONTEND_BASE_URL.rstrip('/')}/accept-invite?token={quote(raw_token, safe='')}"
    )
    email_delivery = send_workspace_invitation(
        email, ws.name, payload.role, invitation_url, expires_at.isoformat()
    )
    if email_delivery == "sent":
        message = "Invitation created and sent by email. It expires in 3 days."
    elif email_delivery == "failed":
        message = "Invitation created, but email delivery failed. Share the one-time link securely; it expires in 3 days."
    else:
        message = "Invitation created. Share the one-time link securely; it expires in 3 days."
    return WorkspaceInviteResponse(
        status="invitation_pending",
        email=email,
        role=payload.role,
        invitation_url=invitation_url,
        expires_at=expires_at,
        message=message,
        email_delivery=email_delivery,
    )
