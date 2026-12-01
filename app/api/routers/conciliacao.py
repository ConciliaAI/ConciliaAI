"""Rotas de conciliação, divergências, notas, contratos e fornecedores."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from ...services import conciliacao_service
from ...services.common import SEM_CACHE
from ..dependencies import exigir_perfil, usuario_autenticado

router = APIRouter(tags=["Conciliação"])


@router.get("/api/ws/{ws}/divergencias")
def divergencias(ws: str, status: str = "aberta"):
    return conciliacao_service.listar_divergencias(ws, status)


@router.post("/api/divergencias/{did:int}/decisao")
def decidir_divergencia(
    did: int,
    corpo: dict,
    u: dict = Depends(exigir_perfil("revisor")),
):
    return conciliacao_service.decidir_divergencia(u, did, corpo)


@router.post("/api/divergencias/{did:int}/aviso")
def avisar_fornecedor(did: int, u: dict = Depends(exigir_perfil("revisor"))):
    """Monta o aviso ao fornecedor com a divergência e registra que foi gerado."""
    return conciliacao_service.gerar_aviso_fornecedor(u, did)


@router.get("/api/ws/{ws}/notas")
def notas(ws: str):
    return conciliacao_service.listar_notas(ws)


@router.get("/api/notas/{nid:int}")
def nota(nid: int):
    return conciliacao_service.detalhar_nota(nid)


@router.post("/api/notas/{nid:int}/xml")
def nota_xml(nid: int, corpo: dict, u: dict = Depends(usuario_autenticado)):
    """O XML é o original completo: exige revisor e motivo, e cada download fica registrado."""
    xml, disposition = conciliacao_service.obter_xml_nota(u, nid, corpo.get("motivo"))
    return Response(
        xml,
        media_type="application/xml",
        headers={"Content-Disposition": disposition, **SEM_CACHE},
    )


@router.get("/api/ws/{ws}/contratos")
def contratos(ws: str):
    return conciliacao_service.listar_contratos(ws)


@router.get("/api/ws/{ws}/fornecedores")
def fornecedores(ws: str):
    return conciliacao_service.listar_fornecedores(ws)


@router.post("/api/ws/{ws}/fornecedores")
def cadastrar_fornecedor(
    ws: str,
    corpo: dict,
    _: dict = Depends(exigir_perfil("revisor")),
):
    """Cadastro manual (ou edição) de um fornecedor do cliente. O CNPJ é a chave."""
    return conciliacao_service.cadastrar_fornecedor(ws, corpo)


@router.post("/api/ws/{ws}/reconciliar")
def reconciliar(ws: str, _: dict = Depends(exigir_perfil("revisor"))):
    return conciliacao_service.reconciliar_workspace(ws)
