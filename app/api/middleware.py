"""Middleware de autenticação e isolamento multi-tenant (deny-by-default)."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .. import auth, config, db
from ..core.errors import ErrorCode
from ..services.workspace_acl import workspace_permitido
from .error_handlers import error_payload, obter_ou_gerar_request_id
from .rate_limit import consumir_limite

PUBLICAS = {"/api/login", "/api/estado", "/api/sair", "/api/contas", "/api/convites/validar", "/api/convites/ativar"}

# Separação entre empresas: tudo é negado, menos o que está nestas duas listas.
# 1. Rotas sem um recurso no caminho: cada uma usa a conta de quem entrou (e não o que vem no pedido).
SEM_RECURSO = {"/api/usuarios", "/api/usuarios/workspaces", "/api/usuarios/perfil", "/api/convites", "/api/convites/criar", "/api/convites/revogar", "/api/clientes", "/api/integracoes", "/api/webhooks", "/api/sessao/status", "/api/sessao/renovar", "/api/sessao/encerrar-todas"}
# 2. Recursos: de qual workspace é cada um. Um tipo novo de rota precisa entrar aqui; senão, responde 404.
_DONO = {
    "docs": "SELECT ws FROM docs WHERE id=?",
    "envios": "SELECT ws FROM envios WHERE id=?",
    "notas": "SELECT ws FROM notas WHERE id=?",
    "divergencias": "SELECT ws FROM divergencias WHERE id=?",
    "documentos-fiscais": "SELECT ws FROM documentos_fiscais WHERE id=?",
    "paginas": "SELECT e.ws FROM paginas p JOIN envios e ON e.id=p.envio_id WHERE p.id=?",
    "integracoes": "SELECT ws FROM integracoes WHERE id=?",
    "webhooks": "SELECT ws FROM webhook_destinos WHERE id=?",
}
_RE_WS = re.compile(r"/api/ws/([^/]+)(?:/.*)?", re.S)
# O número só é aceito na forma normal ("12"), para a conferência e a rota lerem sempre o mesmo registro.
_RE_RECURSO = re.compile(r"/api/([a-z-]+)/([1-9][0-9]{0,17})(?:/.*)?", re.S)


def workspace_do_caminho(caminho: str) -> str | None:
    """Workspace do recurso pedido. None = não reconhecido ou não existe: o acesso é negado."""
    m = _RE_WS.fullmatch(caminho)
    if m:
        return m.group(1)
    m = _RE_RECURSO.fullmatch(caminho)
    if not m or m.group(1) not in _DONO:
        return None
    r = db.q(_DONO[m.group(1)], (int(m.group(2)),), um=True)
    return r["ws"] if r else None


def _resolver_acesso(request: Request, caminho: str) -> tuple[int, str, ErrorCode] | None:
    u = auth.usuario_da_requisicao(request)
    conta = auth.conta_do_usuario(u["usuario"]) if u else None
    if not u or not conta:
        return 401, "Entre na sua conta para continuar.", ErrorCode.AUTH_REQUIRED
    u = {**u, "conta_id": conta}
    request.state.usuario = u
    # Recurso de outra empresa responde igual a um que não existe.
    if caminho not in SEM_RECURSO:
        ws = workspace_do_caminho(caminho)
        if not ws or not workspace_permitido(u, ws):
            return 404, "Não encontrado.", ErrorCode.NOT_FOUND
    return None


def origem_autorizada(request: Request) -> bool:
    """Valida Origin (ou Referer) com correspondência exata à lista confiável.

    Verificação apenas em mutações autenticadas por cookie em produção.
    Integrações Bearer não usam cookie e têm autenticação própria.
    """
    origem = request.headers.get("origin") or request.headers.get("referer")
    if not origem:
        return False
    try:
        p = urlsplit(origem)
        if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
            return False
        origem_normalizada = f"{p.scheme}://{p.netloc}".rstrip("/")
    except ValueError:
        return False
    return origem_normalizada in config.ORIGENS_PERMITIDAS


def registrar_middleware_isolamento(app: FastAPI) -> None:
    @app.middleware("http")
    async def exigir_login(request: Request, chamar):
        rid = obter_ou_gerar_request_id(request)
        caminho = request.scope["path"]  # o mesmo texto, já decodificado, que escolhe a rota

        # Protege ações com cookie contra CSRF antes de executar as rotas.
        # Teste/desenvolvimento continuam com o comportamento anterior.
        if (config.PRODUCAO and request.method in {"POST", "PUT", "PATCH", "DELETE"}
                and request.cookies.get(auth.COOKIE)
                and not caminho.startswith("/api/erp/v1/")
                and not origem_autorizada(request)):
            return JSONResponse(
                error_payload("Origem da requisição não autorizada.", ErrorCode.AUTH_FORBIDDEN),
                status_code=403,
                headers={"X-Request-Id": rid},
            )

        espera = await run_in_threadpool(consumir_limite, request)
        if espera is not None:
            return JSONResponse(
                error_payload(
                    "Limite de requisições excedido. Aguarde antes de tentar novamente.",
                    ErrorCode.AUTH_RATE_LIMITED,
                ),
                status_code=429,
                headers={"Retry-After": str(espera), "X-Request-Id": rid},
            )
        if (
            caminho.startswith("/api/")
            and caminho not in PUBLICAS
            and not caminho.startswith("/api/erp/v1/")

        ):
            negado = await run_in_threadpool(_resolver_acesso, request, caminho)
            if negado:
                status_code, detalhe, codigo = negado
                return JSONResponse(
                    error_payload(detalhe, codigo),
                    status_code=status_code,
                    headers={"X-Request-Id": rid},
                )
        resp = await chamar(request)
        resp.headers.setdefault("X-Request-Id", rid)
        return resp
