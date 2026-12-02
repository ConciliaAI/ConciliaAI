"""Catálogo de códigos de erro e hierarquia de exceções de domínio da Concilia AI."""
from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Códigos estáveis de erro usados internamente e na borda HTTP/ERP."""

    # Autenticação e autorização
    AUTH_REQUIRED = "AUTH_REQUIRED"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    AUTH_FORBIDDEN = "AUTH_FORBIDDEN"
    AUTH_RATE_LIMITED = "AUTH_RATE_LIMITED"
    INTEGRATION_AUTH_INVALID = "INTEGRATION_AUTH_INVALID"
    INTEGRATION_FORBIDDEN = "INTEGRATION_FORBIDDEN"

    # Validação e domínio
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_CNPJ = "INVALID_CNPJ"
    INVALID_DOCUMENT_ACTION = "INVALID_DOCUMENT_ACTION"
    FISCAL_XML_INVALID = "FISCAL_XML_INVALID"

    # Recursos, conflitos e limites
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    IDEMPOTENCY_IN_PROGRESS = "IDEMPOTENCY_IN_PROGRESS"
    IDEMPOTENCY_INDETERMINATE = "IDEMPOTENCY_INDETERMINATE"
    ACCOUNT_DOCUMENT_LIMIT = "ACCOUNT_DOCUMENT_LIMIT"

    # Payloads e formatos
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"

    # Privacidade, cofre, IA e processamento
    PROTECTION_FAILED = "PROTECTION_FAILED"
    VAULT_ERROR = "VAULT_ERROR"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"
    PROCESSING_FAILED = "PROCESSING_FAILED"
    PROCESSING_ERROR = "PROCESSING_ERROR"
    DOCUMENTS_REJECTED = "DOCUMENTS_REJECTED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ConciliaError(Exception):
    """Exceção base de domínio e aplicação, desacoplada do protocolo HTTP."""

    default_code: ErrorCode = ErrorCode.INTERNAL_ERROR
    default_status_code: int = 500

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = ErrorCode(code) if code is not None else self.default_code
        self.status_code = status_code if status_code is not None else self.default_status_code
        self.details = details
        self.headers = dict(headers) if headers else None


class DomainValidationError(ConciliaError, ValueError):
    """Violação de regra ou entrada inválida no domínio (compatível com ValueError)."""

    default_code = ErrorCode.VALIDATION_ERROR
    default_status_code = 400


class AuthenticationError(ConciliaError):
    """Falha de autenticação ou credencial ausente/inválida/expirada."""

    default_code = ErrorCode.AUTH_REQUIRED
    default_status_code = 401


class AuthorizationError(ConciliaError):
    """Usuário ou integração autenticada sem permissão para a operação."""

    default_code = ErrorCode.AUTH_FORBIDDEN
    default_status_code = 403


class ResourceNotFoundError(ConciliaError, LookupError):
    """Recurso inexistente ou inacessível no workspace (compatível com LookupError)."""

    default_code = ErrorCode.NOT_FOUND
    default_status_code = 404


class ConflictError(ConciliaError):
    """Conflito de estado ou violação de idempotência/unicidade."""

    default_code = ErrorCode.CONFLICT
    default_status_code = 409


class RateLimitError(ConciliaError):
    """Limite de tentativas excedido."""

    default_code = ErrorCode.AUTH_RATE_LIMITED
    default_status_code = 429


class PayloadTooLargeError(ConciliaError):
    """Arquivo ou lote excede o limite configurado."""

    default_code = ErrorCode.PAYLOAD_TOO_LARGE
    default_status_code = 413


class UnsupportedMediaTypeError(ConciliaError):
    """Formato de arquivo não permitido."""

    default_code = ErrorCode.UNSUPPORTED_MEDIA_TYPE
    default_status_code = 415


class ExternalServiceError(ConciliaError, RuntimeError):
    """Falha ou indisponibilidade de serviço externo (compatível com RuntimeError)."""

    default_code = ErrorCode.AI_UNAVAILABLE
    default_status_code = 503


class InfrastructureError(ConciliaError, RuntimeError):
    """Falha interna de infraestrutura, persistência ou cofre (compatível com RuntimeError)."""

    default_code = ErrorCode.INTERNAL_ERROR
    default_status_code = 500
