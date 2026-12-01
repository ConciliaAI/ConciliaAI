"""Rotas de autenticação, contas, usuários e estado da sessão."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ... import auth
from ...services import auth_service
from ..dependencies import exigir_perfil

router = APIRouter(tags=["Autenticação e Contas"])


@router.post("/api/login")
def login(corpo: dict):
    token, u = auth_service.login(corpo.get("usuario"), corpo.get("senha"))
    r = JSONResponse(u)
    r.set_cookie(auth.COOKIE, token, max_age=auth.DURACAO, httponly=True, samesite="lax")
    return r


@router.post("/api/contas")
def criar_conta(corpo: dict):
    """Cadastro de uma empresa nova: cria a conta e o primeiro usuário (administrador) e já entra."""
    token, payload = auth_service.criar_conta(corpo)
    r = JSONResponse(payload)
    r.set_cookie(auth.COOKIE, token, max_age=auth.DURACAO, httponly=True, samesite="lax")
    return r


@router.get("/api/usuarios")
def usuarios_da_conta(u: dict = Depends(exigir_perfil("admin"))):
    return auth_service.listar_usuarios(u["conta_id"])


@router.post("/api/usuarios")
def cadastrar_usuario(corpo: dict, u: dict = Depends(exigir_perfil("admin"))):
    """O administrador da conta cadastra outra pessoa da empresa."""
    return auth_service.cadastrar_usuario(u["conta_id"], corpo)


@router.post("/api/sair")
def sair(request: Request):
    auth.sair(request)
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


@router.get("/api/estado")
def estado(request: Request):
    return auth_service.obter_estado(auth.usuario_da_requisicao(request))
