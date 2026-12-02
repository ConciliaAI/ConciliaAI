"""Schemas HTTP de workspaces, configurações e tipos de documento."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest


class CriarClienteRequest(BaseRequest):
    nome: Any = Field(default=None, description="Razão social ou nome do cliente.", json_schema_extra={"type": "string"})
    setor: Any = Field(default="", description="Ramo ou setor do cliente.", json_schema_extra={"type": "string"})
    cnpj: Any = Field(default=None, description="CNPJ opcional com 14 dígitos.", json_schema_extra={"type": "string"})


class SalvarConfigRequest(BaseRequest):
    usar_claude: Any = Field(
        default=None,
        description="Habilita ou desabilita análise por IA (1/0 ou booleano).",
        json_schema_extra={"type": "boolean"},
    )
    limiar: Any = Field(
        default=None,
        description="Limiar mínimo de confiança automática (40 a 99).",
        json_schema_extra={"type": "number"},
    )
    tolerancia: Any = Field(
        default=None,
        description="Tolerância percentual na conciliação de valores (0 a 20).",
        json_schema_extra={"type": "number"},
    )


class NovoTipoRequest(BaseRequest):
    nome: Any = Field(default=None, description="Nome do tipo documental.", json_schema_extra={"type": "string"})
    titulos: Any = Field(
        default="",
        description="Títulos típicos separados por vírgula.",
        json_schema_extra={"type": "string"},
    )
    palavras: Any = Field(
        default="",
        description="Palavras-chave típicas separadas por vírgula.",
        json_schema_extra={"type": "string"},
    )
