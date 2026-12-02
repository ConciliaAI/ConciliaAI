"""Rotas de envio e acompanhamento de lotes na interface Web."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from ... import config
from ...core.errors import PayloadTooLargeError
from ...services import ingestao_service
from ..dependencies import exigir_operacao

router = APIRouter(tags=["Envios"])


@router.post("/api/ws/{ws}/envios")
async def enviar(
    ws: str,
    arquivos: list[UploadFile] = File(...),
    origem: str = Form(""),
    u: dict = Depends(exigir_operacao("envios.criar")),
):
    max_mb = config.MAX_MB
    max_bytes = max_mb * 1024 * 1024
    dados = []
    for a in arquivos:
        conteudo = await a.read(max_bytes + 1)
        if len(conteudo) > max_bytes:
            raise PayloadTooLargeError(
                f"“{a.filename}” passa de {max_mb} MB. Divida o arquivo e envie de novo."
            )
        dados.append((a.filename or "arquivo", conteudo))
    return await run_in_threadpool(ingestao_service.criar_envio_web, ws, u, dados, origem)


@router.get("/api/ws/{ws}/envios")
def envios(ws: str):
    return ingestao_service.listar_envios(ws)


@router.get("/api/envios/{eid:int}")
def envio(eid: int):
    return ingestao_service.detalhar_envio(eid)


@router.post("/api/envios/{eid:int}/pausar")
def pausar(eid: int, _: dict = Depends(exigir_operacao("envios.pausar"))):
    return ingestao_service.pausar_envio(eid)


@router.post("/api/envios/{eid:int}/retomar")
def retomar(eid: int, u: dict = Depends(exigir_operacao("envios.retomar"))):
    return ingestao_service.retomar_envio(eid, u["nome"])


@router.post("/api/envios/{eid:int}/cancelar")
def cancelar(eid: int, u: dict = Depends(exigir_operacao("envios.cancelar"))):
    """Para a leitura de vez. As páginas já lidas ficam guardadas, mas o envio não vira documentos."""
    return ingestao_service.cancelar_envio(eid, u["nome"])


@router.post("/api/envios/{eid:int}/simular-falha")
def simular_falha(eid: int, _: dict = Depends(exigir_operacao("envios.simular_falha"))):
    return ingestao_service.simular_falha(eid)
