"""
Join link (services/join_link): trainer opens and closes joining per batch;
a person looks up their own existing code with employee ID + PIN.

Public routes take only the link code; the trainer routes are by module and
batch. Nothing here creates or changes an access code.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from services import join_link

# "/joining", not "/join": the page is /join/{code}, and in the one-container
# deployment an API route on the same path would answer the browser first.
router = APIRouter(prefix="/joining", tags=["join"])


class By(BaseModel):
    by: str = ""


class JoinRequest(BaseModel):
    emp_id: str = ""
    pin: str = ""
    device: str = ""


@router.get("/manage/{module}/{batch_id}")
def join_status(module: str, batch_id: int, db: Session = Depends(get_db)):
    return join_link.status(db, module, batch_id)


@router.post("/manage/{module}/{batch_id}/open")
def join_open(module: str, batch_id: int, payload: By, db: Session = Depends(get_db)):
    join_link.open_window(db, module, batch_id, payload.by)
    return join_link.status(db, module, batch_id)


@router.post("/manage/{module}/{batch_id}/close")
def join_close(module: str, batch_id: int, payload: By, db: Session = Depends(get_db)):
    join_link.close_window(db, module, batch_id, payload.by)
    return join_link.status(db, module, batch_id)


@router.get("/{link_code}")
def join_info(link_code: str, db: Session = Depends(get_db)):
    return join_link.info(db, link_code)


@router.post("/{link_code}")
def join_lookup(link_code: str, payload: JoinRequest, db: Session = Depends(get_db)):
    return join_link.join(db, link_code, payload.emp_id, payload.pin, payload.device)
