"""DTOs Pydantic v2 para validação e filtragem das fronteiras HTTP."""
from __future__ import annotations

from .auth import CriarContaRequest, CriarUsuarioRequest, LoginRequest, UsuarioPublicoResponse
from .avaliacao import NovaAvaliacaoRequest
from .common import BaseRequest, BaseResponse, OkResponse, RevelarOriginalRequest
from .conciliacao import DecisaoDivergenciaRequest, FornecedorUpsertRequest
from .documentos import DecisaoDocumentoRequest
from .integracoes import (
    CriarIntegracaoRequest,
    DesbloquearRequisicaoRequest,
    ErpDocumentoFiscalResponse,
    ErpDocumentoIdentificadoResponse,
    ErpEnvioDetalheResponse,
    ErpEnvioItemResponse,
    ErpEnviosListaResponse,
    ErpNotaNfseResponse,
    ErpResultadosResponse,
    IntegracaoPublicaResponse,
    RotacionarIntegracaoRequest,
)
from .webhooks import CriarWebhookDestinoRequest
from .workspaces import CriarClienteRequest, NovoTipoRequest, SalvarConfigRequest

__all__ = [
    "BaseRequest",
    "BaseResponse",
    "CriarClienteRequest",
    "CriarContaRequest",
    "CriarIntegracaoRequest",
    "CriarUsuarioRequest",
    "CriarWebhookDestinoRequest",
    "DecisaoDivergenciaRequest",
    "DecisaoDocumentoRequest",
    "DesbloquearRequisicaoRequest",
    "ErpDocumentoFiscalResponse",
    "ErpDocumentoIdentificadoResponse",
    "ErpEnvioDetalheResponse",
    "ErpEnvioItemResponse",
    "ErpEnviosListaResponse",
    "ErpNotaNfseResponse",
    "ErpResultadosResponse",
    "FornecedorUpsertRequest",
    "IntegracaoPublicaResponse",
    "LoginRequest",
    "NovaAvaliacaoRequest",
    "NovoTipoRequest",
    "OkResponse",
    "RevelarOriginalRequest",
    "RotacionarIntegracaoRequest",
    "SalvarConfigRequest",
    "UsuarioPublicoResponse",
]
