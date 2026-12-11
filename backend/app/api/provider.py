"""Provider portal: linked patients, eligibility, PA pre-fill, submit and status.

Every route requires the provider role, and every patient-level route checks
that the member is linked to the provider's NPI. Pre-fill masks the pasted
notes before the one language-model step (fact extraction); the readiness
check is Python rules, and decisions stay with people.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.db.models import Member, Plan, User
from app.db.session import get_db
from app.gateway import audit
from app.services import pa

router = APIRouter(prefix="/api/provider", tags=["provider"])
provider_only = require_role("provider")


def _not_found(error: pa.PaError) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(error))


@router.get("/patients")
def list_patients(
    user: User = Depends(provider_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The members linked to this provider, with only the fields the portal shows."""
    ids = sorted(pa.linked_member_ids(db, user))
    members = db.scalars(select(Member).where(Member.member_id.in_(ids))).all() if ids else []
    plans = {p.plan_id: p.name for p in db.scalars(select(Plan))}
    return {
        "patients": [
            {
                "member_id": m.member_id,
                "name": f"{m.first_name} {m.last_name}",
                "plan": plans.get(m.plan_id, ""),
            }
            for m in members
        ]
    }


@router.get("/patients/{member_id}/eligibility")
def patient_eligibility(
    member_id: str, user: User = Depends(provider_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Eligibility for one linked patient."""
    try:
        member = pa.linked_member(db, user, member_id)
    except pa.PaError as error:
        raise _not_found(error) from error
    audit.append_event(db, event="eligibility_check", user_id=user.id,
                       details={"member": "linked patient"})  # fmt: skip
    return {"member_id": member.member_id, "eligibility": pa.eligibility(db, member)}


@router.get("/pa")
def list_pa(user: User = Depends(provider_only), db: Session = Depends(get_db)) -> dict[str, Any]:
    """PA requests for this provider's linked patients, newest first."""
    return {"requests": [pa.pa_view(p) for p in pa.visible_pas(db, user)]}


class PrefillRequest(BaseModel):
    member_id: str = Field(min_length=3, max_length=16)
    hcpcs_code: str = Field(min_length=4, max_length=8)
    notes: str = Field(min_length=1, max_length=pa.MAX_NOTES_CHARS)


@router.post("/pa/prefill")
def prefill_pa(
    body: PrefillRequest, user: User = Depends(provider_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Pre-fill a PA form from clinical notes and list missing documentation."""
    try:
        result = pa.prefill(db, user, body.member_id, body.hcpcs_code, body.notes)
    except pa.PaError as error:
        code = (
            status.HTTP_404_NOT_FOUND
            if str(error) == pa.NOT_LINKED
            else status.HTTP_422_UNPROCESSABLE_ENTITY
        )
        raise HTTPException(code, str(error)) from error
    audit.append_event(
        db, event="pa_prefill", user_id=user.id,
        details={"procedure": body.hcpcs_code, "missing": len(result["missing"]), "model": result["model"]},
    )  # fmt: skip
    return result


class SubmitRequest(BaseModel):
    draft_id: str = Field(min_length=8, max_length=64)


@router.post("/pa/submit")
def submit_pa(
    body: SubmitRequest, user: User = Depends(provider_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Submit a pre-filled draft. Status is PENDING if complete, NEEDS_INFO if not."""
    try:
        row = pa.submit(db, user, body.draft_id)
    except pa.PaError as error:
        raise _not_found(error) from error
    audit.append_event(db, event="pa_submit", user_id=user.id,
                       details={"pa_id": row.pa_id, "status": row.status})  # fmt: skip
    return {"request": pa.pa_view(row)}
