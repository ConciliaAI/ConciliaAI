"""Webhooks ERP: cadastro por workspace, outbox durável e entrega assinada."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request

from .. import auth, cofre, db
from ..api.schemas import CriarWebhookDestinoRequest

router = APIRouter(prefix="/api/webhooks", tags=["Webhooks ERP"])
EVENTOS = {
    "document.received",
    "document.processing_completed",
    "document.processing_failed",
    "document.rejected",
}
MAX_TENTATIVAS = 8
LEASE_SEGUNDOS = 60
INTERVALO_WORKER = 2
_PARAR = threading.Event()
_THREAD: threading.Thread | None = None


def _admin(request: Request) -> dict:
    return auth.exigir(request, "admin")


def _hosts_permitidos() -> set[str]:
    return {h.strip().lower().rstrip(".") for h in os.environ.get("CONCILIA_WEBHOOK_HOSTS", "").split(",") if h.strip()}


def validar_destino(url: str) -> str:
    """HTTPS apenas, host explicitamente permitido e DNS sem endereços não públicos."""
    if not isinstance(url, str) or len(url) > 2048:
        raise HTTPException(400, "URL de webhook inválida.")
    try:
        partes = urlsplit(url)
        host = (partes.hostname or "").lower().rstrip(".")
        porta = partes.port
    except ValueError:
        raise HTTPException(400, "URL de webhook inválida.") from None
    if (partes.scheme != "https" or not host or partes.username or partes.password
            or partes.fragment or porta not in (None, 443)):
        raise HTTPException(400, "O destino deve ser HTTPS na porta 443, sem credenciais ou fragmento.")
    if host not in _hosts_permitidos():
        raise HTTPException(400, "Domínio não autorizado. Configure CONCILIA_WEBHOOK_HOSTS antes do cadastro.")
    try:
        respostas = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = {ipaddress.ip_address(r[4][0]) for r in respostas}
    except (OSError, ValueError):
        raise HTTPException(400, "Não foi possível validar o DNS do destino.") from None
    if not ips or any(not ip.is_global for ip in ips):
        raise HTTPException(400, "O destino resolve para endereço não público e foi bloqueado.")
    return url


def _eventos(valor) -> list[str]:
    if not isinstance(valor, list) or not valor or any(not isinstance(x, str) for x in valor):
        raise HTTPException(400, "Informe uma lista não vazia de eventos.")
    if len(set(valor)) != len(valor) or not set(valor).issubset(EVENTOS):
        raise HTTPException(400, "Evento inválido ou repetido.")
    return valor


@router.post("")
def criar_destino(request: Request, corpo: CriarWebhookDestinoRequest):
    corpo = corpo.model_dump()
    administrador = _admin(request)
    nome = corpo.get("nome")
    ws = corpo.get("workspace")
    if not isinstance(nome, str) or not nome.strip() or len(nome.strip()) > 120:
        raise HTTPException(400, "Informe um nome de até 120 caracteres.")
    if not isinstance(ws, str) or not ws.strip():
        raise HTTPException(400, "Informe o workspace.")
    if not db.q("SELECT id FROM workspaces WHERE id=? AND conta_id=?", (ws, administrador.get("conta_id")), um=True):
        raise HTTPException(404, "Workspace não encontrado.")
    url = validar_destino(corpo.get("url"))
    eventos = _eventos(corpo.get("eventos"))
    segredo = secrets.token_urlsafe(32)
    agora = datetime.now(timezone.utc).isoformat()

    def persistir(conn):
        cur = conn.execute(
            """INSERT INTO webhook_destinos(ws,nome,url,eventos,segredo_nonce,segredo_cifrado,ativo,criado_em,atualizado_em)
               VALUES(?,?,?,?,?,?,1,?,?)""",
            (ws, nome.strip(), url, json.dumps(eventos), "", "", agora, agora),
        )
        destino_id = cur.lastrowid
        cifrado = cofre.cifrar_texto(segredo, f"webhook:{destino_id}")
        conn.execute("UPDATE webhook_destinos SET segredo_cifrado=? WHERE id=?", (cifrado, destino_id))
        return destino_id

    destino_id = db.transacao(persistir)
    return {
        "id": destino_id, "nome": nome.strip(), "workspace": ws,
        "url": url, "eventos": eventos, "ativo": True,
        "segredo": segredo,
        "aviso": "Guarde o segredo agora. Ele não será exibido novamente.",
    }


@router.get("")
def listar_destinos(request: Request):
    administrador = _admin(request)
    return db.q(
        """SELECT d.id,d.nome,d.ws AS workspace,d.url,d.eventos,d.ativo,d.criado_em,d.atualizado_em
           FROM webhook_destinos d JOIN workspaces w ON w.id=d.ws
           WHERE w.conta_id=? ORDER BY d.id DESC""",
        (administrador.get("conta_id"),),
    )




@router.get("/{destino_id}/entregas")
def listar_entregas(request: Request, destino_id: int, limite: int = 50):
    administrador = _admin(request)
    if limite < 1 or limite > 100:
        raise HTTPException(400, "Limite deve ficar entre 1 e 100.")
    destino = db.q(
        """SELECT d.id FROM webhook_destinos d JOIN workspaces w ON w.id=d.ws
           WHERE d.id=? AND w.conta_id=?""",
        (destino_id, administrador.get("conta_id")), um=True,
    )
    if not destino:
        raise HTTPException(404, "Destino não encontrado.")
    return db.q(
        """SELECT id,evento_id,tipo_evento,status,tentativas,ultimo_status_http,
                  ultimo_erro,criado_em,atualizado_em,entregue_em
           FROM webhook_entregas WHERE destino_id=? ORDER BY id DESC LIMIT ?""",
        (destino_id, limite),
    )


@router.delete("/{destino_id}")
def desativar_destino(request: Request, destino_id: int):
    administrador = _admin(request)
    registro = db.q(
        """SELECT d.id FROM webhook_destinos d JOIN workspaces w ON w.id=d.ws
           WHERE d.id=? AND w.conta_id=?""",
        (destino_id, administrador.get("conta_id")), um=True,
    )
    if not registro:
        raise HTTPException(404, "Destino não encontrado.")
    db.alterar("UPDATE webhook_destinos SET ativo=0,atualizado_em=? WHERE id=?",
               (datetime.now(timezone.utc).isoformat(), destino_id))
    return {"ok": True}


def publicar_evento(ws: str, tipo: str, dados: dict) -> int:
    """Cria entregas independentes por destino; payload não contém conteúdo fiscal ou dados pessoais."""
    if tipo not in EVENTOS:
        raise ValueError("Tipo de evento de webhook não suportado.")
    destinos = db.q("SELECT id,eventos FROM webhook_destinos WHERE ws=? AND ativo=1", (ws,))
    if not destinos:
        return 0
    evento_id = str(uuid.uuid4())
    envelope = {
        "id": evento_id,
        "type": tipo,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "workspace_id": ws,
        "data": dados,
    }
    payload = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    agora = time.time()
    criado = db.agora()
    def persistir(conn):
        total = 0
        for destino in destinos:
            if tipo not in json.loads(destino["eventos"] or "[]"):
                continue
            conn.execute(
                """INSERT OR IGNORE INTO webhook_entregas
                   (destino_id,ws,evento_id,tipo_evento,payload,status,tentativas,proxima_tentativa,
                    criado_em,atualizado_em)
                   VALUES(?,?,?,?,?,'pendente',0,?,?,?)""",
                (destino["id"], ws, evento_id, tipo, payload, agora, criado, criado),
            )
            total += 1
        return total
    return db.transacao(persistir)


def _reivindicar():
    agora = time.time()
    def claim(conn):
        sql = """SELECT id,destino_id,payload,tentativas FROM webhook_entregas
                 WHERE (status='pendente' AND proxima_tentativa<=?)
                    OR (status='enviando' AND lease_ate<=?)
                 ORDER BY proxima_tentativa,id LIMIT 1"""
        if db.POSTGRES:
            sql += " FOR UPDATE SKIP LOCKED"
        item = conn.execute(sql, (agora, agora)).fetchone()
        if not item:
            return None
        cur = conn.execute(
            """UPDATE webhook_entregas SET status='enviando',lease_ate=?,tentativas=tentativas+1,atualizado_em=?
               WHERE id=? AND ((status='pendente' AND proxima_tentativa<=?)
                 OR (status='enviando' AND lease_ate<=?))""",
            (agora + LEASE_SEGUNDOS, db.agora(), item["id"], agora, agora),
        )
        if cur.rowcount != 1:
            return None
        return dict(item)
    return db.transacao(claim)


def _enviar(item: dict) -> None:
    destino = db.q("SELECT * FROM webhook_destinos WHERE id=? AND ativo=1", (item["destino_id"],), um=True)
    if not destino:
        db.alterar("UPDATE webhook_entregas SET status='falhou',ultimo_erro=?,atualizado_em=? WHERE id=?",
                   ("Destino desativado.", db.agora(), item["id"]))
        return
    try:
        url = validar_destino(destino["url"])
        segredo = cofre.decifrar_texto(destino["segredo_cifrado"], f"webhook:{destino['id']}").encode()
        corpo = item["payload"].encode()
        timestamp = str(int(time.time()))
        assinatura = hmac.new(segredo, timestamp.encode() + b"." + corpo, hashlib.sha256).hexdigest()
        resposta = httpx.post(
            url, content=corpo, headers={
                "Content-Type": "application/json",
                "X-Concilia-Event": json.loads(item["payload"])["type"],
                "X-Concilia-Delivery": str(item["id"]),
                "X-Concilia-Timestamp": timestamp,
                "X-Concilia-Signature": f"sha256={assinatura}",
            }, timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False,
        )
        status = resposta.status_code
        if 200 <= status < 300:
            db.alterar(
                """UPDATE webhook_entregas SET status='entregue',ultimo_status_http=?,ultimo_erro=NULL,
                   lease_ate=NULL,entregue_em=?,atualizado_em=? WHERE id=? AND status='enviando'""",
                (status, db.agora(), db.agora(), item["id"]),
            )
            return
        erro = f"Destino respondeu HTTP {status}."
    except Exception as exc:
        status = None
        erro = f"Falha de entrega: {type(exc).__name__}."
    tentativas = item["tentativas"] + 1
    if tentativas >= MAX_TENTATIVAS:
        estado, proxima = "falhou", time.time()
    else:
        estado = "pendente"
        proxima = time.time() + min(3600, 5 * (2 ** (tentativas - 1)))
    db.alterar(
        """UPDATE webhook_entregas SET status=?,proxima_tentativa=?,lease_ate=NULL,
           ultimo_status_http=?,ultimo_erro=?,atualizado_em=? WHERE id=? AND status='enviando'""",
        (estado, proxima, status, erro[:240], db.agora(), item["id"]),
    )


def _loop():
    while not _PARAR.is_set():
        try:
            item = _reivindicar()
            if item:
                _enviar(item)
                continue
        except Exception:
            pass
        _PARAR.wait(INTERVALO_WORKER)


def iniciar_worker():
    global _THREAD
    if _THREAD and _THREAD.is_alive():
        return
    _PARAR.clear()
    _THREAD = threading.Thread(target=_loop, name="concilia-webhooks", daemon=True)
    _THREAD.start()


def encerrar_worker(timeout: float = 5.0):
    _PARAR.set()
    if _THREAD and _THREAD.is_alive():
        _THREAD.join(timeout=timeout)
