"""Rotas de lote de exemplo e avaliação com gabarito sintético."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...services import avaliacao_service
from ..dependencies import exigir_operacao
from ..schemas.avaliacao import NovaAvaliacaoRequest

router = APIRouter(tags=["Avaliação e Demonstração"])


@router.post("/api/ws/{ws}/exemplo")
def enviar_exemplo(ws: str, u: dict = Depends(exigir_operacao("avaliacao.exemplo"))):
    """Envia um lote fictício de contratos, aditivos e notas (para demonstração)."""
    return avaliacao_service.enviar_exemplo(ws, u)


@router.post("/api/ws/{ws}/avaliacao")
def nova_avaliacao(
    ws: str,
    corpo: NovaAvaliacaoRequest | None = None,
    u: dict = Depends(exigir_operacao("avaliacao.executar")),
):
    """Gera um lote sintético com gabarito e envia para medir o acerto da IA."""
    return avaliacao_service.nova_avaliacao(
        ws,
        u,
        corpo.model_dump(exclude_unset=True) if corpo else None,
    )


@router.get("/api/ws/{ws}/avaliacoes")
def avaliacoes(ws: str):
    return avaliacao_service.listar_avaliacoes(ws)
