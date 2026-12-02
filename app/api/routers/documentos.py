"""Rotas de consulta, revelação, exclusão, busca e exportação PDF/ZIP de documentos."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ...services import documento_service
from ...services.common import SEM_CACHE
from ..dependencies import exigir_operacao, usuario_autenticado
from ..schemas.common import RevelarOriginalRequest

router = APIRouter(tags=["Documentos e Páginas"])


@router.get("/api/paginas/{pid:int}/imagem")
def imagem(
    pid: int,
    largura: int = 0,
    revelar: int = 0,
    u: dict = Depends(usuario_autenticado),
):
    jpeg, headers = documento_service.obter_imagem_pagina(u, pid, largura, revelar)
    return Response(jpeg, media_type="image/jpeg", headers=headers)


@router.get("/api/ws/{ws}/documentos")
def documentos(ws: str):
    return documento_service.listar_documentos(ws)


@router.get("/api/docs/{did:int}")
def doc(did: int):
    return documento_service.detalhar_documento(did)


@router.delete("/api/docs/{did:int}")
def excluir_documento(did: int, u: dict = Depends(exigir_operacao("documentos.excluir"))):
    return documento_service.excluir_documento(u, did)


@router.post("/api/docs/{did:int}/revelar")
def revelar(did: int, corpo: RevelarOriginalRequest, u: dict = Depends(usuario_autenticado)):
    return JSONResponse(
        documento_service.revelar_documento(u, did, corpo.motivo),
        headers=SEM_CACHE,
    )


@router.get("/api/ws/{ws}/documentos.zip")
def baixar_tudo(ws: str):
    """Todos os documentos prontos, em PDF pesquisável, numa pasta por tipo."""
    arquivo_zip, nome = documento_service.abrir_zip_documentos(ws)

    def _iterar():
        try:
            while bloco := arquivo_zip.read(65536):
                yield bloco
        finally:
            arquivo_zip.close()

    return StreamingResponse(
        _iterar(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


@router.get("/api/docs/{did:int}/pdf")
def pdf_pesquisavel(did: int):
    conteudo_pdf, disposition = documento_service.gerar_pdf_documento(did)
    return Response(
        conteudo_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": disposition},
    )


@router.get("/api/ws/{ws}/busca")
def busca(ws: str, q: str = ""):
    return documento_service.buscar_documentos(ws, q)
