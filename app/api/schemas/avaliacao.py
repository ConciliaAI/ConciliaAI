"""Schemas HTTP de lotes sintéticos e avaliação."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest


class NovaAvaliacaoRequest(BaseRequest):
    fornecedores: Any = Field(
        default=8,
        description="Quantidade de fornecedores sintéticos (entre 7 e 20).",
        json_schema_extra={"type": "integer"},
    )
    digitalizar: Any = Field(
        default=True,
        description="Quando True, gera lote TIFF simulando digitalização.",
        json_schema_extra={"type": "boolean"},
    )
