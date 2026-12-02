"""Schemas HTTP da administração de credenciais e dos endpoints ERP v1."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from .common import BaseRequest, BaseResponse


class CriarIntegracaoRequest(BaseRequest):
    nome: Any = Field(default=None, description="Nome identificador da integração ERP.", json_schema_extra={"type": "string"})
    ws: Any = Field(default=None, description="ID do workspace vinculado à credencial.", json_schema_extra={"type": "string"})
    permissoes: Any = Field(
        default=None,
        description="Lista de escopos: documents:write (envio), documents:read (status e contagens), results:read (dados fiscais estruturados).",
        json_schema_extra={"type": "array"},
    )
    expira_em: Any = Field(
        default=None,
        description="Data/hora futura de expiração em ISO 8601 com fuso horário.",
        json_schema_extra={"type": "string"},
    )


class RotacionarIntegracaoRequest(BaseRequest):
    expira_em: Any = Field(
        default=None,
        description="Nova data/hora futura de expiração em ISO 8601 com fuso horário.",
        json_schema_extra={"type": "string"},
    )


class DesbloquearRequisicaoRequest(BaseRequest):
    confirmar_processamento_encerrado: Any = Field(
        default=None,
        description="Campo opcional de confirmação operacional.",
        json_schema_extra={"type": "boolean"},
    )


class IntegracaoPublicaResponse(BaseResponse):
    id: int
    nome: str
    workspace: str
    token_prefix: str | None = None
    permissoes: list[str]
    ativa: bool
    criada_em: str
    expira_em: str | None = None
    revogada_em: str | None = None
    ultimo_acesso: str | None = None


class ErpEnvioItemResponse(BaseResponse):
    """Resumo público de envio ERP sem metadados livres ou detalhes internos de erro."""

    id: int
    criado_em: str | None = None
    status: str
    total: int | None = 0
    feitas: int | None = 0
    retomadas: int | None = 0
    motor: str | None = None
    terminado_em: str | None = None
    notas_xml: int | None = 0
    erro_codigo: str | None = None
    erro_mensagem: str | None = None


class ErpEnviosListaResponse(BaseResponse):
    items: list[ErpEnvioItemResponse]
    limit: int
    offset: int
    total: int


class ErpEnvioDetalheResponse(ErpEnvioItemResponse):
    ws: str
    documentos_identificados: int
    notas_nfse: int
    documentos_fiscais: int


class ErpDocumentoIdentificadoResponse(BaseResponse):
    id: int
    tipo: str
    conf: int | None = None
    pag_ini: int | None = None
    pag_fim: int | None = None
    status: str
    criado_em: str | None = None
    subtipo: str | None = None
    subtipo_revisao: int | bool | None = None


class ErpNotaNfseResponse(BaseResponse):
    id: int
    numero: str | None = None
    data_emissao: str | None = None
    competencia: str | None = None
    valor: float | None = None
    valor_liquido: float | None = None
    status: str | None = None
    origem: str | None = None


class ErpDocumentoFiscalResponse(BaseResponse):
    id: int
    modelo: str | None = None
    tipo: str | None = None
    versao: str | None = None
    numero: str | None = None
    chave: str | None = None
    emissao: str | None = None
    criado_em: str | None = None


class ErpResultadosResponse(BaseResponse):
    envio_id: int
    documentos_identificados: list[ErpDocumentoIdentificadoResponse]
    notas_nfse: list[ErpNotaNfseResponse]
    documentos_fiscais: list[ErpDocumentoFiscalResponse]
    observacao: str
