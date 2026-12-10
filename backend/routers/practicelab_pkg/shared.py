"""Shared constants and helpers used across practicelab sub-routers."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Chart, Specialty
from config import settings

IP_SPECIALTIES = {Specialty.IP_DRG}

# NOTE: "ED" here means Edits & Denials (rubric-graded), NOT Emergency Department.
# Emergency Dept specialties are ED_FACILITY / ED_PROFEE / ED_SINGLE_PATH below.
ED_SPECIALTIES = {Specialty.EDITS, Specialty.DENIALS}

# Professional-claim specialties (CMS-1500 / 837P). Every professional claim
# carries diagnosis pointers linking each CPT line to the diagnoses justifying
# it; facility claims (UB-04 / 837I) have none.
POINTER_SPECIALTIES = {
    Specialty.SURGERY,
    Specialty.ED_PROFEE,
    Specialty.EM,
}

# Diagnosis-only work — CPTs are auto-coded upstream in most orgs, so the coder
# enters no procedures. These need their own weights; borrowing the OP config
# would hand out the full CPT weight for free.
DX_ONLY_SPECIALTIES = {Specialty.ANCILLARY}

SINGLE_PATH_SPECIALTIES = {Specialty.ED_SINGLE_PATH}

# Where a CPT line can carry a unit count. IP-DRG codes procedures in ICD-10-PCS
# and has no CPT block at all; Ancillary is diagnosis-only; Edits & Denials are
# rubric-graded, so a units column there is a cell that cannot score.
NO_UNITS_SPECIALTIES = {
    Specialty.IP_DRG,
    Specialty.ANCILLARY,
    Specialty.EDITS,
    Specialty.DENIALS,
}

DPO_SPECIALTIES = {
    Specialty.IP_DRG,
    Specialty.ED_FACILITY,
    Specialty.SDS,
    Specialty.SURGERY,
    Specialty.ANCILLARY,
    Specialty.ED_SINGLE_PATH,
    # E/M code, Dx and Procedure, counted the DPO way (2026-12).
    Specialty.EM,
    Specialty.ED_PROFEE,
}

MASTER_PASSPHRASE = settings.MASTER_ADMIN_PASSPHRASE


def _is_ip(specialty: Specialty) -> bool:
    return specialty in IP_SPECIALTIES


def _is_ed(specialty: Specialty) -> bool:
    """Edits/Denials rubric grading — not Emergency Department."""
    return specialty in ED_SPECIALTIES


def _is_surgery(specialty: Specialty) -> bool:
    return specialty == Specialty.SURGERY


def _uses_pointers(specialty: Specialty) -> bool:
    return specialty in POINTER_SPECIALTIES


def _is_dx_only(specialty: Specialty) -> bool:
    return specialty in DX_ONLY_SPECIALTIES


def _is_single_path(specialty: Specialty) -> bool:
    return specialty in SINGLE_PATH_SPECIALTIES


def _uses_units(specialty: Specialty) -> bool:
    return specialty not in NO_UNITS_SPECIALTIES


def _uses_dpo(specialty: Specialty) -> bool:
    return specialty in DPO_SPECIALTIES


def dpo_reported(batch) -> bool:
    """
    Whether a batch's code accuracy (DPO) appears in trainer screens, PDFs,
    Excel and analytics: the specialty computes it AND the batch has it on
    (dpo_reports, default on). It is always computed and stored, so switching
    it back on loses nothing. Whether the CODER sees it is batch.use_dpo.
    """
    if batch is None or not _uses_dpo(getattr(batch, "specialty", None)):
        return False
    return getattr(batch, "dpo_reports", True) is not False


def _find_chart(db: Session, chart_number: str):
    """
    Look a chart up by number, ignoring case and surrounding whitespace.

    Chart numbers are issued upper-case, but they are typed by hand into
    spreadsheets. An exact match reported "not found" for a chart that exists,
    which reads as a missing chart rather than a typo — the trainer goes looking
    for the wrong problem.
    """
    cleaned = (chart_number or "").strip()
    if not cleaned:
        return None
    return (db.query(Chart)
            .filter(func.upper(func.trim(Chart.chart_number)) == cleaned.upper())
            .first())


def assert_batch_open(db, batch_id, action: str = "modify results"):
    """
    Refuse to mutate a graded result in a closed batch.

    Closing is the point at which results become the record. Only
    /results/{id}/drg-decision enforced this; DRG review, ED rubric scoring and
    session re-grade all wrote to closed batches silently. Reopening (master
    passphrase) is the way back, so this never strands a force-closed batch.
    """
    from fastapi import HTTPException
    from models import Batch, BatchStatus

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch and batch.status == BatchStatus.CLOSED:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot {action} — batch '{batch.name}' is closed. "
                   "Reopen it first if this needs to change.",
        )
    return batch
