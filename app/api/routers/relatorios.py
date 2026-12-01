"""Rotas de relatórios mensais e exportação CSV."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from ...services import relatorio_service

router = APIRouter(tags=["Relatórios"])


@router.get("/api/ws/{ws}/relatorios")
def relatorios(ws: str, mes: str = ""):
    return relatorio_service.resumo_mensal(ws, mes)


@router.get("/api/ws/{ws}/relatorio.csv")
def relatorio(ws: str, tipo: str = "divergencias"):
    csv_texto, nome = relatorio_service.gerar_csv(ws, tipo)
    return Response(
        csv_texto,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
