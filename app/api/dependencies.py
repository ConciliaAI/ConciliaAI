"""Dependências FastAPI reutilizáveis para autenticação e autorização."""
from __future__ import annotations

from fastapi import Request

from .. import auth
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
