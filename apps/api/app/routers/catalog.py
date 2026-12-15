from fastapi import APIRouter

from ..schemas import PackOut, PacksOut
from ..services.catalog import list_packs

router = APIRouter()


@router.get("/packs", response_model=PacksOut)
def get_packs():
    """可用的预置课包（学科）。"""
    return PacksOut(packs=[PackOut(**p) for p in list_packs()])
