"""Rotas de documentos fiscais XML (NF-e 55, NFC-e 65 e CT-e 57)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from ...services import fiscal_service
from ...services.common import SEM_CACHE
from ..dependencies import usuario_autenticado
from ..schemas.common import RevelarOriginalRequest

router = APIRouter(tags=["Documentos Fiscais"])


@router.get("/api/ws/{ws}/documentos-fiscais")
def listar_documentos_fiscais(ws: str, modelo: str = ""):
    return fiscal_service.listar_documentos_fiscais(ws, modelo)


@router.get("/api/documentos-fiscais/{fid:int}")
def detalhar_documento_fiscal(fid: int):
    return fiscal_service.detalhar_documento_fiscal(fid)


@router.post("/api/documentos-fiscais/{fid:int}/revelar")
def revelar_documento_fiscal(
    fid: int,
    corpo: RevelarOriginalRequest,
    u: dict = Depends(usuario_autenticado),
):
    return JSONResponse(
        fiscal_service.revelar_documento_fiscal(u, fid, corpo.motivo),
        headers=SEM_CACHE,
    )
