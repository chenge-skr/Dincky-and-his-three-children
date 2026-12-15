"""用户输入的自然语言 → 预填建课表单。"""
from fastapi import APIRouter

from ..schemas import IntakeIn, IntakeOut
from ..services import intake as intake_service
from ..services.catalog import list_packs

router = APIRouter()


@router.post("/intake/parse", response_model=IntakeOut)
def parse_intake(body: IntakeIn):
    result = intake_service.parse(body.text, history=body.history, clarify=body.clarify)
    matched = next(
        (p["id"] for p in list_packs() if p.get("subject") == result["subject"]),
        None,
    )
    return IntakeOut(**result, matched_pack=matched)
