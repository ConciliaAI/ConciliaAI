"""Rotas de autenticação, contas, usuários e estado da sessão."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ... import auth, config
from ...services import auth_service, convites_service
from ...services.workspace_acl import consultar_politica, atualizar_politica
from ..dependencies import exigir_operacao
from ..schemas.auth import (
    CriarContaRequest,
    CriarConviteRequest,
    AtivarConviteRequest,
    ValidarConviteRequest,
    RevogarConviteRequest,
    AlterarPerfilRequest,
    AlterarWorkspacesUsuarioRequest,
    CriarUsuarioRequest,
    LoginRequest,
    UsuarioPublicoResponse,
)

router = APIRouter(tags=["Autenticação e Contas"])


@router.post("/api/login")
def login(corpo: LoginRequest):
    token, u = auth_service.login(corpo.usuario, corpo.senha)
    r = JSONResponse(u)
    r.set_cookie(auth.COOKIE, token, max_age=auth.max_age_cookie(token), httponly=True, secure=config.PRODUCAO, samesite="lax")
    return r


@router.post("/api/contas")
def criar_conta(corpo: CriarContaRequest):
    """Cadastro de uma empresa nova: cria a conta e o primeiro usuário (administrador) e já entra."""
    token, payload = auth_service.criar_conta(corpo.model_dump(exclude_unset=True))
    r = JSONResponse(payload)
    r.set_cookie(auth.COOKIE, token, max_age=auth.max_age_cookie(token), httponly=True, secure=config.PRODUCAO, samesite="lax")
    return r


@router.get("/api/usuarios", response_model=list[UsuarioPublicoResponse])
def usuarios_da_conta(u: dict = Depends(exigir_operacao("usuarios.listar"))):
    return auth_service.listar_usuarios(u["conta_id"])


@router.post("/api/usuarios", response_model=UsuarioPublicoResponse)
def cadastrar_usuario(corpo: CriarUsuarioRequest, u: dict = Depends(exigir_operacao("usuarios.criar"))):
    """O administrador da conta cadastra outra pessoa da empresa."""
    if config.PRODUCAO:
        from ...core.errors import AuthorizationError
        raise AuthorizationError("Em produção, cadastre pessoas por convite seguro.")
    return auth_service.cadastrar_usuario(u["conta_id"], corpo.model_dump(exclude_unset=True))


@router.post("/api/convites/criar")
def criar_convite(corpo: CriarConviteRequest,
                  u: dict = Depends(exigir_operacao("usuarios.convites.criar"))):
    """Gera token único, visível apenas nesta resposta (copie o link)."""
    return JSONResponse(convites_service.criar_convite(u, corpo.model_dump()), headers={"Cache-Control": "no-store"})


@router.get("/api/convites")
def listar_convites(u: dict = Depends(exigir_operacao("usuarios.convites.listar"))):
    return JSONResponse(convites_service.listar_convites(u["conta_id"]), headers={"Cache-Control": "no-store"})


@router.post("/api/convites/revogar")
def revogar_convite(corpo: RevogarConviteRequest,
                    u: dict = Depends(exigir_operacao("usuarios.convites.revogar"))):
    convites_service.revogar_convite(u, corpo.usuario)
    return {"ok": True}


@router.post("/api/convites/validar")
def validar_convite(corpo: ValidarConviteRequest):
    return JSONResponse(convites_service.consultar_convite(corpo.token), headers={"Cache-Control": "no-store"})


@router.post("/api/convites/ativar")
def ativar_convite(corpo: AtivarConviteRequest):
    """Não faz login automaticamente: a pessoa define senha e depois entra."""
    return JSONResponse(convites_service.ativar_convite(corpo.token, corpo.senha), headers={"Cache-Control": "no-store"})


@router.post("/api/usuarios/perfil")
def alterar_perfil(corpo: AlterarPerfilRequest,
                   u: dict = Depends(exigir_operacao("usuarios.perfil.alterar"))):
    return convites_service.alterar_perfil(
        u, corpo.usuario, corpo.perfil, corpo.senha_admin
    )


@router.get("/api/sessao/status")
def consultar_sessao(request: Request):
    """Retorna somente os prazos da sessão autenticada."""
    return auth.status_sessao(request)


@router.get("/api/usuarios/workspaces")
def consultar_vinculos(usuario: str, u: dict = Depends(exigir_operacao("usuarios.workspaces.ler"))):
    """Consulta políticas somente de usuários da própria empresa."""
    return consultar_politica(u["conta_id"], usuario)


@router.post("/api/usuarios/workspaces")
def definir_vinculos(
    corpo: AlterarWorkspacesUsuarioRequest,
    u: dict = Depends(exigir_operacao("usuarios.workspaces.gerenciar")),
):
    """Define o conjunto completo e explícito de workspaces do usuário."""
    return atualizar_politica(u["conta_id"], corpo.usuario, corpo.restrito, corpo.workspaces)


@router.post("/api/sessao/renovar")
def renovar_sessao(request: Request):
    """Troca o identificador da sessão e invalida o cookie anterior."""
    token = auth.renovar_sessao(request)
    r = JSONResponse({"ok": True})
    r.set_cookie(auth.COOKIE, token, max_age=auth.max_age_cookie(token),
                 httponly=True, secure=config.PRODUCAO, samesite="lax")
    return r


@router.post("/api/sessao/encerrar-todas")
def encerrar_todas(request: Request, u: dict = Depends(exigir_operacao("sessao.encerrar_todas"))):
    """Encerra todas as sessões do próprio usuário, inclusive a atual."""
    auth.encerrar_todas_sessoes(u["usuario"])
    resposta = JSONResponse({"ok": True})
    resposta.delete_cookie(auth.COOKIE)
    return resposta


@router.post("/api/sair")
def sair(request: Request):
    auth.sair(request)
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


@router.get("/api/estado")
def estado(request: Request):
    return auth_service.obter_estado(auth.usuario_da_requisicao(request))
