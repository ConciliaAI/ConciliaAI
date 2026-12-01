"""Tradução centralizada de exceções de domínio e HTTP para respostas JSON padronizadas."""
from __future__ import annotations

import logging
import re
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..core.errors import ConciliaError, ErrorCode

log = logging.getLogger("concilia.errors")

_RE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_STATUS_PARA_CODIGO: dict[int, ErrorCode] = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.AUTH_REQUIRED,
    403: ErrorCode.AUTH_FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.CONFLICT,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.AUTH_RATE_LIMITED,
}


def codigo_por_status(status_code: int) -> ErrorCode:
    """Resolve o ErrorCode padrão para um código de status HTTP."""
    if status_code in _STATUS_PARA_CODIGO:
        return _STATUS_PARA_CODIGO[status_code]
    return ErrorCode.INTERNAL_ERROR if status_code >= 500 else ErrorCode.VALIDATION_ERROR


def error_payload(detail: Any, error_code: ErrorCode | str) -> dict[str, Any]:
    """Constrói envelope JSON retrocompatível sem dados variáveis (preserva 404 anti-enumeração)."""
    return {
        "detail": detail,
        "error_code": error_code.value if isinstance(error_code, ErrorCode) else str(error_code),
    }


def obter_ou_gerar_request_id(request: Request) -> str:
    """Reaproveita X-Request-Id seguro da requisição ou gera um identificador novo."""
    existente = getattr(request.state, "request_id", None)
    if isinstance(existente, str) and existente:
        return existente
    recebido = (request.headers.get("x-request-id") or "").strip()
    rid = recebido if _RE_REQUEST_ID.fullmatch(recebido) else uuid4().hex
    request.state.request_id = rid
    return rid


def _headers_com_request_id(
    request: Request,
    headers: dict[str, str] | None = None,
) -> dict[str, str]:
    saida = dict(headers) if headers else {}
    saida["X-Request-Id"] = obter_ou_gerar_request_id(request)
    return saida


def register_error_handlers(app: FastAPI) -> None:
    """Registra os handlers globais na instância FastAPI."""

    @app.exception_handler(ConciliaError)
    async def handle_concilia_error(request: Request, exc: ConciliaError) -> JSONResponse:
        rid = obter_ou_gerar_request_id(request)
        if exc.status_code >= 500:
            log.error(
                "Erro interno controlado [%s] request_id=%s path=%s: %s",
                exc.code,
                rid,
                request.url.path,
                exc.message,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.message, exc.code),
            headers=_headers_com_request_id(request, exc.headers),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        codigo = codigo_por_status(exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.detail, codigo),
            headers=_headers_com_request_id(request, dict(exc.headers) if exc.headers else None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload(exc.errors(), ErrorCode.VALIDATION_ERROR),
            headers=_headers_com_request_id(request),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        rid = obter_ou_gerar_request_id(request)
        log.exception(
            "Erro inesperado nao tratado request_id=%s path=%s",
            rid,
            request.url.path,
        )
        return JSONResponse(
            status_code=500,
            content=error_payload("Erro interno inesperado.", ErrorCode.INTERNAL_ERROR),
            headers=_headers_com_request_id(request),
        )
