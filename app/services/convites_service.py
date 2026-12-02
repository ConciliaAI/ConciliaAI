"""SEG.04 — convites de uso único e alteração controlada de privilégios.

Tokens aleatórios não são persistidos em claro. Ativação e consumo são atômicos
no banco compartilhado, prevenindo o uso concorrente do mesmo convite.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from .. import auth, config, db
from ..core.errors import (AuthenticationError, AuthorizationError,
                           DomainValidationError, ResourceNotFoundError)
from .workspace_acl import atualizar_politica

PRAZO_CONVITE = 24 * 3600
PERFIS_CONVIDAVEIS = frozenset({"operador", "revisor"})
PERFIS = frozenset({"operador", "revisor", "admin"})


def _auditar(conta_id: str, acao: str, ator: str, alvo: str,
             perfil_anterior: str | None = None, perfil_novo: str | None = None) -> None:
    """Registra o evento no mesmo contexto transacional, sem credenciais."""
    db.x("""INSERT INTO auditoria_seguranca
         (id, conta_id, acao, ator, alvo, perfil_anterior, perfil_novo, quando)
         VALUES(?,?,?,?,?,?,?,?)""",
         (secrets.token_hex(16), conta_id, acao, ator, alvo,
          perfil_anterior, perfil_novo, time.time()))


def _hash(token: str) -> str:
    if not isinstance(token, str) or len(token) > 256:
        raise DomainValidationError("Convite inválido.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def criar_convite(administrador: dict, dados: dict) -> dict:
    usuario = dados.get("usuario")
    nome = dados.get("nome")
    perfil = dados.get("perfil", "operador")
    restrito = dados.get("restrito", True)
    workspaces = dados.get("workspaces", [])
    if perfil not in PERFIS_CONVIDAVEIS:
        raise DomainValidationError("Convites somente para operador ou revisor.")
    if not isinstance(usuario, str) or not isinstance(nome, str):
        raise DomainValidationError("Informe usuário e nome.")
    if not isinstance(restrito, bool) or not isinstance(workspaces, list) or any(
        not isinstance(ws, str) for ws in workspaces
    ) or len(workspaces) != len(set(workspaces)) or len(workspaces) > 1000:
        raise DomainValidationError("Vínculos de workspace inválidos.")
    usuario, nome = usuario.strip().lower(), nome.strip()
    if not re.fullmatch(r"[a-z0-9._@-]{3,60}", usuario) or not 2 <= len(nome) <= 120:
        raise DomainValidationError("Informe um usuário e nome válidos.")
    if db.q("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)):
        raise DomainValidationError("Esse usuário já existe.")
    if workspaces:
        existentes = {w["id"] for w in db.q(
            "SELECT id FROM workspaces WHERE conta_id=?", (administrador["conta_id"],)
        )}
        if not set(workspaces).issubset(existentes):
            raise ResourceNotFoundError("Workspace não encontrado.")
    token = secrets.token_urlsafe(32)
    agora = time.time()
    def gravar(_conn):
        # Revoga convites não consumidos anteriores para o mesmo login.
        db.alterar("""UPDATE convites_usuarios SET revogado_em=?
                     WHERE conta_id=? AND usuario=? AND consumido_em IS NULL AND revogado_em IS NULL""",
                  (agora, administrador["conta_id"], usuario))
        db.x("""INSERT INTO convites_usuarios
            (token_hash, conta_id, usuario, nome, perfil, workspaces_json,
             restrito, criado_por, criado_em, expira_em)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (_hash(token), administrador["conta_id"], usuario, nome, perfil,
             json.dumps(workspaces), int(restrito), administrador["usuario"],
             agora, agora + PRAZO_CONVITE))
        _auditar(administrador["conta_id"], "convite.criado",
                 administrador["usuario"], usuario, perfil_novo=perfil)
    db.transacao(gravar)
    return {"token": token, "usuario": usuario, "nome": nome, "perfil": perfil,
            "expira_em": agora + PRAZO_CONVITE}


def _convite_vigente(token: str):
    convite = db.q("SELECT * FROM convites_usuarios WHERE token_hash=?",
                  (_hash(token),), um=True)
    if not convite or convite["consumido_em"] is not None or convite["revogado_em"] is not None or (
        convite["expira_em"] <= time.time()
    ):
        raise DomainValidationError("Convite inválido, expirado ou já utilizado.")
    return convite


def consultar_convite(token: str) -> dict:
    convite = _convite_vigente(token)
    return {"usuario": convite["usuario"], "nome": convite["nome"],
            "perfil": convite["perfil"], "expira_em": convite["expira_em"]}


def ativar_convite(token: str, senha: str) -> dict:
    if not isinstance(senha, str) or len(senha) < 12 or len(senha) > 256:
        raise DomainValidationError("A senha deve ter de 12 a 256 caracteres.")
    if config.PRODUCAO and senha in auth.SENHAS_DEMONSTRACAO:
        raise DomainValidationError("Senha de demonstração não permitida.")
    token_hash = _hash(token)
    agora = time.time()
    senha_hash = auth.hash_senha(senha)

    def gravar(_conn):
        # CAS condicional: só uma ativação obtém a marca de consumo.
        alteradas = db.alterar("""UPDATE convites_usuarios SET consumido_em=?
            WHERE token_hash=? AND consumido_em IS NULL AND revogado_em IS NULL AND expira_em>?""",
            (agora, token_hash, agora))
        if alteradas != 1:
            raise DomainValidationError("Convite inválido, expirado ou já utilizado.")
        convite = db.q("SELECT * FROM convites_usuarios WHERE token_hash=?",
                      (token_hash,), um=True)
        if convite["perfil"] not in PERFIS_CONVIDAVEIS:
            raise AuthorizationError("Perfil de convite não permitido.")
        # Um workspace removido ou transferido desde a emissão invalida a ativação.
        workspaces = json.loads(convite["workspaces_json"])
        existentes = {w["id"] for w in db.q(
            "SELECT id FROM workspaces WHERE conta_id=?", (convite["conta_id"],)
        )}
        if not set(workspaces).issubset(existentes):
            raise ResourceNotFoundError("Workspace não encontrado.")
        if db.q("SELECT 1 FROM usuarios WHERE usuario=?", (convite["usuario"],)):
            raise DomainValidationError("Esse usuário já foi cadastrado.")
        db.x("INSERT INTO usuarios(usuario,nome,perfil,senha_hash,conta_id) VALUES(?,?,?,?,?)",
             (convite["usuario"], convite["nome"], convite["perfil"],
              senha_hash, convite["conta_id"]))
        # Política pré-configurada impede exposição inicial a outros workspaces.
        atualizar_politica(convite["conta_id"], convite["usuario"],
                          bool(convite["restrito"]), workspaces)
        _auditar(convite["conta_id"], "convite.ativado",
                 convite["usuario"], convite["usuario"], perfil_novo=convite["perfil"])
        return {"usuario": convite["usuario"], "nome": convite["nome"],
                "perfil": convite["perfil"]}
    return db.transacao(gravar)


def listar_convites(conta_id: str) -> list[dict]:
    return db.q("""SELECT usuario,nome,perfil,criado_em,expira_em,consumido_em,revogado_em
                FROM convites_usuarios WHERE conta_id=? ORDER BY criado_em DESC LIMIT 100""",
                (conta_id,))


def revogar_convite(administrador: dict, usuario: str) -> None:
    def gravar(_conn):
        alteradas = db.alterar("""UPDATE convites_usuarios SET revogado_em=?
            WHERE usuario=? AND conta_id=? AND consumido_em IS NULL
              AND revogado_em IS NULL""",
            (time.time(), usuario, administrador["conta_id"]))
        if alteradas != 1:
            raise ResourceNotFoundError("Convite não encontrado ou já encerrado.")
        _auditar(administrador["conta_id"], "convite.revogado",
                 administrador["usuario"], usuario)
    db.transacao(gravar)


def alterar_perfil(administrador: dict, usuario: str, perfil: str, senha_admin: str) -> dict:
    """Mudança privilegiada exige senha atual, não aceita alterações do próprio perfil."""
    if perfil not in PERFIS or not isinstance(senha_admin, str):
        raise DomainValidationError("Perfil ou senha de confirmação inválidos.")
    if usuario == administrador["usuario"]:
        raise DomainValidationError("Não é possível alterar seu próprio perfil.")
    atual = db.q("SELECT senha_hash FROM usuarios WHERE usuario=? AND conta_id=?",
                 (administrador["usuario"], administrador["conta_id"]), um=True)
    if not atual or not auth.confere_senha(senha_admin, atual["senha_hash"]):
        raise AuthenticationError("Senha de confirmação incorreta.")
    def gravar(_conn):
        alvo = db.q("SELECT perfil FROM usuarios WHERE usuario=? AND conta_id=?",
                    (usuario, administrador["conta_id"]), um=True)
        if not alvo:
            raise ResourceNotFoundError("Usuário não encontrado.")
        if alvo["perfil"] == "admin" and perfil != "admin":
            outros = db.q("SELECT COUNT(*) c FROM usuarios WHERE conta_id=? AND perfil='admin'",
                          (administrador["conta_id"],), um=True)["c"]
            if outros <= 1:
                raise DomainValidationError("A empresa precisa manter um administrador.")
        db.alterar("UPDATE usuarios SET perfil=? WHERE usuario=? AND conta_id=?",
                   (perfil, usuario, administrador["conta_id"]))
        # Alteração de privilégios não conserva sessões ou cookies anteriores.
        auth.encerrar_todas_sessoes(usuario)
        _auditar(administrador["conta_id"], "perfil.alterado",
                 administrador["usuario"], usuario, alvo["perfil"], perfil)
        return {"usuario": usuario, "perfil": perfil}
    return db.transacao(gravar)
