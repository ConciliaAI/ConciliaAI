"""DTOs HTTP para cadastro de destinos de webhook."""
from __future__ import annotations

from typing import Any
from pydantic import Field
from .common import BaseRequest


class CriarWebhookDestinoRequest(BaseRequest):
    nome: Any = Field(default=None, description="Nome identificador do destino.", json_schema_extra={"type": "string"})
    workspace: Any = Field(default=None, description="Workspace ao qual o destino pertence.", json_schema_extra={"type": "string"})
    url: Any = Field(default=None, description="URL HTTPS autorizada para receber eventos.", json_schema_extra={"type": "string"})
    eventos: Any = Field(default=None, description="Lista de eventos que este destino receberá.", json_schema_extra={"type": "array"})
