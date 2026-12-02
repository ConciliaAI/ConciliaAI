"""Dependências FastAPI reutilizáveis para autenticação e autorização."""
from __future__ import annotations

from fastapi import Request

from .. import auth
from .permissoes import OPERACOES, validar_operacao
from ..core.errors import AuthenticationError, ErrorCode


def usuario_autenticado(request: Request) -> dict:
    u = getattr(request.state, "usuario", None) or auth.usuario_da_requisicao(request)
    if not u:
        raise AuthenticationError("Entre na sua conta para continuar.", code=ErrorCode.AUTH_REQUIRED)
    if "conta_id" not in u:
        conta = auth.conta_do_usuario(u["usuario"])
        if not conta:
            raise AuthenticationError("Entre na sua conta para continuar.", code=ErrorCode.AUTH_REQUIRED)
        u = {**u, "conta_id": conta}
        request.state.usuario = u
    return u


def exigir_perfil(perfil_minimo: str):
    """Cria dependência FastAPI que exige perfil mínimo e garante conta_id."""

    def dependencia(request: Request) -> dict:
        u = auth.exigir(request, perfil_minimo)
        if "conta_id" not in u:
            conta = auth.conta_do_usuario(u["usuario"])
            if not conta:
                raise AuthenticationError("Entre na sua conta para continuar.", code=ErrorCode.AUTH_REQUIRED)
            u = {**u, "conta_id": conta}
            request.state.usuario = u
        return u

    return dependencia


def exigir_operacao(nome: str):
    """Autorização por operação, com perfil atual consultado na autenticação.

    Em rotas /api/ws/{ws}, verifica também a titularidade do workspace.
    A proteção de recursos por ID permanece no middleware multi-tenant.
    """
    if nome not in OPERACOES:
        raise ValueError(f"Operação RBAC não cadastrada: {nome}")

    def dependencia(request: Request) -> dict:
        from ..core.errors import ResourceNotFoundError
        from ..services.common import workspace_da_conta

        u = usuario_autenticado(request)
        validar_operacao(u.get("perfil"), nome)
        ws = request.path_params.get("ws")
        if ws is not None and not workspace_da_conta(ws, u["conta_id"]):
            raise ResourceNotFoundError("Não encontrado.")
        return u

    return dependencia
