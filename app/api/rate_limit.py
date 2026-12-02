"""Limitação distribuída de requisições por IP, persistida no banco compartilhado.

A identidade usa apenas o endereço do socket (request.client.host). Cabeçalhos
X-Forwarded-For não são confiáveis sem uma configuração explícita de proxy confiável.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
import threading

from fastapi import Request

from .. import auth, db

log = logging.getLogger("concilia.rate_limit")

JANELA_SEGUNDOS = 60
_trava_limpeza = threading.Lock()
_ultima_limpeza = 0

LIMITES = {
    "login": 60,
    "cadastro": 5,
    "ativar_convite": 10,
    "alterar_perfil": 10,
    "erp": 60,
    "api": 120,
}


def _grupo(caminho: str) -> str:
    if caminho == "/api/login":
        return "login"
    if caminho == "/api/usuarios/perfil":
        return "alterar_perfil"
    if caminho in ("/api/convites/ativar", "/api/convites/validar"):
        return "ativar_convite"
    if caminho == "/api/contas":
        return "cadastro"
    if caminho.startswith("/api/erp/v1/"):
        return "erp"
    return "api"


def _chave(request: Request, grupo: str, inicio: int) -> str:
    # Não persistir IP em claro. CONCILIA_SEGREDO deve ser estável entre instâncias.
    ip = request.client.host if request.client else "desconhecido"
    material = ip.encode("utf-8")
    identificador = hmac.new(auth._segredo(), material, hashlib.sha256).hexdigest()
    return f"{grupo}:{identificador}:{inicio}"


def consumir_limite(request: Request) -> int | None:
    """Consome uma unidade; retorna Retry-After em segundos quando excedido."""
    caminho = request.scope.get("path", "")
    if not caminho.startswith("/api/"):
        return None

    grupo = _grupo(caminho)
    limite = LIMITES[grupo]
    agora = int(time.time())
    inicio = agora - (agora % JANELA_SEGUNDOS)
    chave = _chave(request, grupo, inicio)
    fim_janela = inicio + JANELA_SEGUNDOS

    def operacao(conn):
        # A inserção idempotente cria o contador em zero. UPDATE condicional é
        # atômico no SQLite e no PostgreSQL, inclusive com múltiplos workers.
        conn.execute(
            """INSERT OR IGNORE INTO api_rate_limits
               (chave, requisicoes, atualizado_em) VALUES(?, 0, ?)""",
            (chave, agora),
        )
        cursor = conn.execute(
            """UPDATE api_rate_limits
               SET requisicoes = requisicoes + 1, atualizado_em = ?
               WHERE chave = ? AND requisicoes < ?""",
            (agora, chave, limite),
        )
        return cursor.rowcount == 1

    try:
        permitido = db.transacao(operacao)
    except Exception:
        # O banco também é necessário para servir as rotas. Falha fechada para
        # não transformar indisponibilidade do limitador em bypass de proteção.
        log.exception("Falha ao consultar o limitador de requisições")
        return JANELA_SEGUNDOS

    if permitido:
        # A limpeza é oportunista, no máximo uma vez por minuto por processo,
        # para não transformar cada requisição em uma escrita adicional.
        global _ultima_limpeza
        if agora - _ultima_limpeza >= JANELA_SEGUNDOS:
            with _trava_limpeza:
                if agora - _ultima_limpeza >= JANELA_SEGUNDOS:
                    try:
                        db.alterar(
                            "DELETE FROM api_rate_limits WHERE atualizado_em < ?",
                            (agora - 2 * JANELA_SEGUNDOS,),
                        )
                        _ultima_limpeza = agora
                    except Exception:
                        log.warning("Não foi possível limpar contadores antigos do rate limiting")
        return None

    return max(1, fim_janela - agora)
