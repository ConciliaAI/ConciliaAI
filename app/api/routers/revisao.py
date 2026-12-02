"""Rotas da fila de revisão humana de leitura e fronteiras."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...services import revisao_service
from ..dependencies import exigir_operacao
from ..schemas.documentos import DecisaoDocumentoRequest

router = APIRouter(tags=["Revisão Humana"])


@router.get("/api/ws/{ws}/pendencias")
def pendencias(ws: str):
    return revisao_service.listar_pendencias(ws)


@router.post("/api/docs/{did:int}/decisao")
def decisao(did: int, corpo: DecisaoDocumentoRequest, u: dict = Depends(exigir_operacao("documentos.decidir"))):
    return revisao_service.registrar_decisao_documento(u, did, corpo.model_dump(exclude_unset=True))
