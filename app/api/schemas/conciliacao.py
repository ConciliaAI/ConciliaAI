"""Schemas HTTP de conciliação, divergências e fornecedores."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest


class DecisaoDivergenciaRequest(BaseRequest):
    acao: Any = Field(
        default=None,
        description="Ação sobre a divergência (aprovar, rejeitar ou reabrir).",
        json_schema_extra={"type": "string"},
    )
    comentario: Any = Field(
        default="",
        description="Comentário do revisor (obrigatório quando acao=rejeitar).",
        json_schema_extra={"type": "string"},
    )


class FornecedorUpsertRequest(BaseRequest):
    cnpj: Any = Field(default=None, description="CNPJ do fornecedor (14 dígitos).", json_schema_extra={"type": "string"})
    nome: Any = Field(default=None, description="Razão social do fornecedor.", json_schema_extra={"type": "string"})
    email: Any = Field(default=None, description="E-mail de contato do fornecedor.", json_schema_extra={"type": "string"})
    telefone: Any = Field(default=None, description="Telefone de contato.", json_schema_extra={"type": "string"})
    responsavel: Any = Field(default=None, description="Nome do responsável comercial.", json_schema_extra={"type": "string"})
