"""SEG.02 — ACL de workspaces por usuário (com isolamento de conta).

Contas legadas permanecem irrestritas até configuração explícita pelo admin.
Uma política restrita sem vínculos nega todos os workspaces. Administradores
mantêm acesso integral à conta para evitar bloqueio administrativo acidental.
"""
from __future__ import annotations

from .. import db
from ..core.errors import DomainValidationError, ResourceNotFoundError


def workspace_permitido(usuario: dict, ws: str) -> bool:
    """Titularidade de conta + política individual; nunca confiar em ws do cliente."""
    if not usuario or not usuario.get("usuario") or not usuario.get("conta_id"):
        return False
    alvo = db.q("SELECT conta_id FROM workspaces WHERE id=?", (ws,), um=True)
    if not alvo or alvo["conta_id"] != usuario["conta_id"]:
        return False
    if usuario.get("perfil") == "admin":
        return True
    politica = db.q("SELECT restrito FROM politicas_workspace_usuario WHERE usuario=?",
                   (usuario["usuario"],), um=True)
    if not politica or not politica["restrito"]:
        return True  # compatibilidade explícita com contas existentes
    return bool(db.q("SELECT 1 FROM usuario_workspaces WHERE usuario=? AND ws=?",
                     (usuario["usuario"], ws)))


def listar_permitidos(usuario: dict) -> list[dict]:
    """A lista exibida pelo frontend nunca inclui workspaces proibidos."""
    todos = db.q("SELECT * FROM workspaces WHERE conta_id=? ORDER BY ordem",
                 (usuario["conta_id"],))
    if usuario.get("perfil") == "admin":
        return todos
    politica = db.q("SELECT restrito FROM politicas_workspace_usuario WHERE usuario=?",
                   (usuario["usuario"],), um=True)
    if not politica or not politica["restrito"]:
        return todos
    permitidos = {linha["ws"] for linha in db.q(
        "SELECT ws FROM usuario_workspaces WHERE usuario=?", (usuario["usuario"],)
    )}
    return [ws for ws in todos if ws["id"] in permitidos]


def consultar_politica(conta_id: str, usuario: str) -> dict:
    alvo = db.q("SELECT usuario, perfil FROM usuarios WHERE usuario=? AND conta_id=?",
                (usuario, conta_id), um=True)
    if not alvo:
        raise ResourceNotFoundError("Usuário não encontrado.")
    politica = db.q("SELECT restrito FROM politicas_workspace_usuario WHERE usuario=?",
                   (usuario,), um=True)
    vinculos = db.q("""SELECT w.ws FROM usuario_workspaces w
        JOIN workspaces c ON c.id=w.ws
        WHERE w.usuario=? AND c.conta_id=? ORDER BY w.ws""", (usuario, conta_id))
    return {"usuario": usuario, "restrito": bool(politica and politica["restrito"]),
            "workspaces": [linha["ws"] for linha in vinculos]}


def atualizar_politica(conta_id: str, usuario: str, restrito: bool, workspaces: list[str]) -> dict:
    """Troca integral e atomicamente a lista. Rejeita IDs de outras contas."""
    if not isinstance(restrito, bool) or not isinstance(workspaces, list) or any(
        not isinstance(ws, str) for ws in workspaces
    ):
        raise DomainValidationError("Informe uma política válida.")
    if len(workspaces) != len(set(workspaces)):
        raise DomainValidationError("Workspaces duplicados.")
    if len(workspaces) > 1000:
        raise DomainValidationError("Número excessivo de workspaces.")

    def gravar(_conn):
        alvo = db.q("SELECT perfil FROM usuarios WHERE usuario=? AND conta_id=?",
                    (usuario, conta_id), um=True)
        if not alvo:
            raise ResourceNotFoundError("Usuário não encontrado.")
        if alvo["perfil"] == "admin" and restrito:
            raise DomainValidationError("Administradores devem conservar acesso integral à empresa.")
        if workspaces:
            existentes = {w["id"] for w in db.q(
                "SELECT id FROM workspaces WHERE conta_id=?", (conta_id,)
            )}
            if not set(workspaces).issubset(existentes):
                raise ResourceNotFoundError("Workspace não encontrado.")
        db.x("""INSERT INTO politicas_workspace_usuario(usuario, restrito) VALUES(?,?)
                ON CONFLICT(usuario) DO UPDATE SET restrito=excluded.restrito""",
             (usuario, int(restrito)))
        db.x("DELETE FROM usuario_workspaces WHERE usuario=?", (usuario,))
        for ws in workspaces if restrito else ():
            db.x("INSERT INTO usuario_workspaces(usuario, ws) VALUES(?,?)", (usuario, ws))
    db.transacao(gravar)
    return consultar_politica(conta_id, usuario)
