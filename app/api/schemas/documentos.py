"""Schemas HTTP para decisão de revisão e subtipos documentais."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest


class DecisaoDocumentoRequest(BaseRequest):
    acao: Any = Field(
        default=None,
        description="Ação na fila de revisão (confirmar, dividir, juntar, pedir, reprocessar, corrigir_subtipo).",
        json_schema_extra={"type": "string"},
    )
    tipo: Any = Field(default=None, description="Tipo documental escolhido.", json_schema_extra={"type": "string"})
    subtipo: Any = Field(default=None, description="Subtipo escolhido quando acao=corrigir_subtipo.", json_schema_extra={"type": "string"})
    pagina: Any = Field(default=None, description="Página inicial do segundo documento ao dividir.", json_schema_extra={"type": "integer"})
