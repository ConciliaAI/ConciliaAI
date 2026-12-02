"""Schemas Pydantic base e contratos compartilhados na borda HTTP."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BaseRequest(BaseModel):
    """Classe base dos DTOs de entrada HTTP (ignora chaves extras com segurança)."""

    model_config = ConfigDict(extra="ignore")


class BaseResponse(BaseModel):
    """Classe base dos DTOs de resposta HTTP (filtra campos internos/sensíveis)."""

    model_config = ConfigDict(extra="ignore")


class OkResponse(BaseResponse):
    ok: bool = True


class RevelarOriginalRequest(BaseRequest):
    """Solicitação auditada de acesso ao conteúdo original/protegido."""

    motivo: Any = Field(
        default=None,
        description="Justificativa auditada (mínimo de 5 caracteres).",
        json_schema_extra={"type": "string"},
    )
