"""Schemas HTTP de autenticação, contas e usuários."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest, BaseResponse


class LoginRequest(BaseRequest):
    usuario: Any = Field(default=None, description="Login do usuário.", json_schema_extra={"type": "string"})
    senha: Any = Field(default=None, description="Senha da conta.", json_schema_extra={"type": "string"})


class CriarContaRequest(BaseRequest):
    empresa: Any = Field(default=None, description="Nome da empresa ou escritório.", json_schema_extra={"type": "string"})
    nome: Any = Field(default=None, description="Nome do administrador inicial.", json_schema_extra={"type": "string"})
    usuario: Any = Field(default=None, description="Login do administrador inicial.", json_schema_extra={"type": "string"})
    senha: Any = Field(default=None, description="Senha (mínimo 8 caracteres).", json_schema_extra={"type": "string"})


class CriarUsuarioRequest(BaseRequest):
    nome: Any = Field(default=None, description="Nome completo da pessoa.", json_schema_extra={"type": "string"})
    usuario: Any = Field(default=None, description="Login único.", json_schema_extra={"type": "string"})
    senha: Any = Field(default=None, description="Senha inicial (mínimo 8 caracteres).", json_schema_extra={"type": "string"})
    perfil: Any = Field(
        default="operador",
        description="Perfil hierárquico (admin, revisor ou operador).",
        json_schema_extra={"type": "string"},
    )


class UsuarioPublicoResponse(BaseResponse):
    usuario: str
    nome: str
    perfil: str


class AlterarWorkspacesUsuarioRequest(BaseRequest):
    """Definição integral de vínculos por administrador da mesma conta."""
    usuario: str
    restrito: bool
    workspaces: list[str]


class CriarConviteRequest(BaseRequest):
    usuario: str
    nome: str
    perfil: str = "operador"
    restrito: bool = True
    workspaces: list[str] = Field(default_factory=list)


class ValidarConviteRequest(BaseRequest):
    token: str


class AtivarConviteRequest(BaseRequest):
    token: str
    senha: str


class RevogarConviteRequest(BaseRequest):
    usuario: str


class AlterarPerfilRequest(BaseRequest):
    usuario: str
    perfil: str
    senha_admin: str
