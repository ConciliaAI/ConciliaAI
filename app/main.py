"""Ponto de entrada da aplicação Concilia AI (FastAPI + SPA + Worker)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse

from . import arquivos as armazenamento
from . import auth, config, originais, seed
from .api.error_handlers import register_error_handlers
from .api.middleware import PUBLICAS, SEM_RECURSO, _DONO, registrar_middleware_isolamento
from .api.routers.auth import router as auth_router
from .api.routers.avaliacao import router as avaliacao_router
from .api.routers.conciliacao import router as conciliacao_router
from .api.routers.documentos import router as documentos_router
from .api.routers.envios import router as envios_router
from .api.routers.fiscais import router as fiscais_router
from .api.routers.relatorios import router as relatorios_router
from .api.routers.revisao import router as revisao_router
from .api.routers.workspaces import router as workspaces_router
from .integrations.admin import router as integracoes_router
from .integrations.erp import router as erp_router
from .integrations.webhooks import router as webhooks_router, iniciar_worker as iniciar_webhooks, encerrar_worker as encerrar_webhooks
from .services import documento_service, relatorio_service, revisao_service
from .services.common import workspace_da_conta
from .services.runtime import encerrar_trabalhador, iniciar_trabalhador, trabalhador

MAX_MB = config.MAX_MB
MAX_BYTES = MAX_MB * 1024 * 1024
FRONT_PRONTO = config.BASE / "frontend" / "dist"

# Fachadas legadas mantidas para compatibilidade de testes existentes.
_decidir = revisao_service.decidir_documento
_CsvSeguro = relatorio_service.CsvSeguro
_destacar = documento_service.destacar_trecho


@asynccontextmanager
async def vida(application: FastAPI):
    if config.PRODUCAO and config.ACESSO_LIVRE:
        raise RuntimeError("CONCILIA_ACESSO_LIVRE deve ser 0 em produção.")
    originais.conferir_chave()  # sem a chave certa, o sistema não abre
    seed.semear()
    auth.criar_usuarios_padrao()
    iniciar_trabalhador()
    iniciar_webhooks()
    try:
        yield
    finally:
        encerrar_webhooks()
        encerrar_trabalhador()
        armazenamento.aguardar()


def create_app() -> FastAPI:
    application = FastAPI(title="Concilia AI", lifespan=vida)
    register_error_handlers(application)
    registrar_middleware_isolamento(application)

    for router in (
        auth_router,
        workspaces_router,
        envios_router,
        documentos_router,
        revisao_router,
        conciliacao_router,
        fiscais_router,
        relatorios_router,
        avaliacao_router,
        integracoes_router,
        erp_router,
        webhooks_router,
    ):
        application.include_router(router)

    @application.get("/")
    def tela():
        pagina = FRONT_PRONTO / "index.html"
        return FileResponse(
            pagina if pagina.exists() else config.WEB / "index.html",
            headers={"Cache-Control": "no-store"},
        )

    # Arquivos do front novo ficam por último: as rotas /api têm prioridade.
    if (FRONT_PRONTO / "index.html").exists():
        from fastapi.staticfiles import StaticFiles

        application.mount("/", StaticFiles(directory=FRONT_PRONTO), name="front")

    return application


app = create_app()

__all__ = [
    "FRONT_PRONTO",
    "MAX_BYTES",
    "MAX_MB",
    "PUBLICAS",
    "SEM_RECURSO",
    "_CsvSeguro",
    "_DONO",
    "_decidir",
    "_destacar",
    "app",
    "create_app",
    "trabalhador",
    "workspace_da_conta",
]
