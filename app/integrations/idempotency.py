"""Serviço transacional de idempotência ERP com lease, heartbeat e fencing.

Os campos de lease usam timestamps ISO 8601 em UTC. Os campos legados
criada_em/atualizada_em preservam o formato usado pelo restante do sistema.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .. import db


LEASE_SEGUNDOS = 300
RETENCAO_DIAS = 90
HEARTBEAT_SEGUNDOS = 60


def _agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(data: datetime) -> str:
    return data.astimezone(timezone.utc).isoformat(timespec="seconds")


def _registrar_evento(conn, integracao_id, ws, endpoint, acao, status):
    conn.execute(
        """INSERT INTO integracao_eventos(integracao_id, ws, acao, endpoint, status, quando)
           VALUES(?,?,?,?,?,?)""",
        (integracao_id, ws, acao, endpoint, status, _iso(_agora_utc())),
    )


def _resultado_existente(registro):
    if registro["status"] == "concluido":
        if registro["resposta_status"] is not None and registro["resposta_json"]:
            return {
                "acao": "reproduzir",
                "resposta_status": registro["resposta_status"],
                "resposta_json": registro["resposta_json"],
            }
        return {"acao": "indeterminado"}
    if registro["status"] == "indeterminado":
        return {"acao": "indeterminado"}
    return {"acao": "ocupada"}


def reservar(integracao_id: int, ws: str, chave: str, fingerprint: str, endpoint: str) -> dict:
    """Cria ou recupera atomicamente uma reserva; nunca retoma envio já associado."""
    agora = _agora_utc()
    agora_iso = _iso(agora)
    lease_ate = _iso(agora + timedelta(seconds=LEASE_SEGUNDOS))
    tentativa_id = uuid4().hex
    atualizado = db.agora()

    def operacao(conn):
        # A chave volta a ser utilizável somente após a retenção de uma resposta concluída.
        conn.execute(
            """DELETE FROM integracao_requisicoes
               WHERE integracao_id=? AND chave=? AND status='concluido'
                 AND retencao_ate IS NOT NULL AND retencao_ate<=?""",
            (integracao_id, chave, agora_iso),
        )

        inserido = conn.execute(
            """INSERT INTO integracao_requisicoes
               (integracao_id, chave, fingerprint, tentativa_id, status,
                lease_ate, heartbeat_em, criada_em, atualizada_em)
               VALUES(?,?,?,?,'processando',?,?,?,?)
               ON CONFLICT(integracao_id, chave) DO NOTHING""",
            (integracao_id, chave, fingerprint, tentativa_id,
             lease_ate, agora_iso, atualizado, atualizado),
        )
        if inserido.rowcount == 1:
            _registrar_evento(
                conn, integracao_id, ws, endpoint, "recebimento_iniciado", 202
            )
            return {"acao": "assumida", "tentativa_id": tentativa_id}

        registro = conn.execute(
            """SELECT fingerprint, tentativa_id, status, envio_id,
                      resposta_status, resposta_json, lease_ate
               FROM integracao_requisicoes
               WHERE integracao_id=? AND chave=?""",
            (integracao_id, chave),
        ).fetchone()
        if not registro:
            raise RuntimeError("A reserva idempotente desapareceu durante a leitura.")

        # O fingerprint é validado antes de qualquer reprodução ou recuperação.
        if registro["fingerprint"] != fingerprint:
            return {"acao": "conflito"}

        resultado = _resultado_existente(registro)
        if resultado["acao"] != "ocupada":
            return resultado

        # Reservas antigas sem lease não podem ser consideradas abandonadas com segurança.
        lease_atual = registro["lease_ate"]
        if not lease_atual or lease_atual > agora_iso:
            return {"acao": "ocupada"}

        if registro["envio_id"] is not None:
            alterado = conn.execute(
                """UPDATE integracao_requisicoes
                   SET status='indeterminado', lease_ate=NULL, atualizada_em=?
                   WHERE integracao_id=? AND chave=? AND tentativa_id=?
                     AND status='processando' AND lease_ate<=? AND envio_id IS NOT NULL""",
                (atualizado, integracao_id, chave, registro["tentativa_id"], agora_iso),
            )
            if alterado.rowcount == 1:
                _registrar_evento(
                    conn, integracao_id, ws, endpoint,
                    "recebimento_indeterminado", 409,
                )
            return {"acao": "indeterminado"}

        retomada = conn.execute(
            """UPDATE integracao_requisicoes
               SET tentativa_id=?, lease_ate=?, heartbeat_em=?, atualizada_em=?
               WHERE integracao_id=? AND chave=? AND tentativa_id=?
                 AND status='processando' AND envio_id IS NULL
                 AND lease_ate IS NOT NULL AND lease_ate<=?""",
            (tentativa_id, lease_ate, agora_iso, atualizado,
             integracao_id, chave, registro["tentativa_id"], agora_iso),
        )
        if retomada.rowcount == 1:
            _registrar_evento(
                conn, integracao_id, ws, endpoint, "recebimento_retomado", 202
            )
            return {"acao": "assumida", "tentativa_id": tentativa_id}

        atualizado_registro = conn.execute(
            """SELECT status, resposta_status, resposta_json
               FROM integracao_requisicoes WHERE integracao_id=? AND chave=?""",
            (integracao_id, chave),
        ).fetchone()
        return _resultado_existente(atualizado_registro) if atualizado_registro else {
            "acao": "ocupada"
        }

    return db.transacao(operacao)


def renovar(integracao_id: int, chave: str, tentativa_id: str) -> bool:
    """Renova apenas um lease ainda válido pertencente à tentativa atual."""
    agora = _agora_utc()
    agora_iso = _iso(agora)
    novo_lease = _iso(agora + timedelta(seconds=LEASE_SEGUNDOS))

    def operacao(conn):
        cur = conn.execute(
            """UPDATE integracao_requisicoes
               SET lease_ate=?, heartbeat_em=?, atualizada_em=?
               WHERE integracao_id=? AND chave=? AND tentativa_id=?
                 AND status='processando' AND lease_ate>?""",
            (novo_lease, agora_iso, db.agora(),
             integracao_id, chave, tentativa_id, agora_iso),
        )
        return cur.rowcount == 1

    return db.transacao(operacao)


def vincular(conn, integracao_id: int, chave: str, tentativa_id: str, envio_id: int) -> None:
    """Fencing: o envio só pode ser associado pela tentativa dona de um lease válido."""
    agora_iso = _iso(_agora_utc())
    cur = conn.execute(
        """UPDATE integracao_requisicoes
           SET envio_id=?, heartbeat_em=?, atualizada_em=?
           WHERE integracao_id=? AND chave=? AND tentativa_id=?
             AND status='processando' AND lease_ate>? AND envio_id IS NULL""",
        (envio_id, agora_iso, db.agora(),
         integracao_id, chave, tentativa_id, agora_iso),
    )
    if cur.rowcount != 1:
        raise RuntimeError(
            "A tentativa perdeu a reserva idempotente antes de associar o envio."
        )


def concluir(
    integracao_id: int, ws: str, chave: str, tentativa_id: str,
    envio_id: int, resposta_status: int, resposta_json: str, endpoint: str,
) -> bool:
    """Persiste a resposta reproduzível e inicia a retenção de 90 dias."""
    agora = _agora_utc()
    agora_iso = _iso(agora)
    retencao_ate = _iso(agora + timedelta(days=RETENCAO_DIAS))

    def operacao(conn):
        cur = conn.execute(
            """UPDATE integracao_requisicoes
               SET status='concluido', envio_id=?, resposta_status=?, resposta_json=?,
                   concluida_em=?, retencao_ate=?, lease_ate=NULL, heartbeat_em=?,
                   atualizada_em=?
               WHERE integracao_id=? AND chave=? AND tentativa_id=?
                 AND status='processando' AND lease_ate>?""",
            (envio_id, resposta_status, resposta_json, agora_iso, retencao_ate,
             agora_iso, db.agora(), integracao_id, chave, tentativa_id, agora_iso),
        )
        if cur.rowcount != 1:
            return False
        _registrar_evento(
            conn, integracao_id, ws, endpoint, "recebimento_concluido", resposta_status
        )
        return True

    return db.transacao(operacao)


def indeterminar(
    integracao_id: int, ws: str, chave: str, tentativa_id: str, endpoint: str
) -> bool:
    """Marca falha sem apagar o envio eventualmente criado."""
    def operacao(conn):
        cur = conn.execute(
            """UPDATE integracao_requisicoes
               SET status='indeterminado', lease_ate=NULL, atualizada_em=?
               WHERE integracao_id=? AND chave=? AND tentativa_id=?
                 AND status='processando'""",
            (db.agora(), integracao_id, chave, tentativa_id),
        )
        if cur.rowcount != 1:
            return False
        _registrar_evento(
            conn, integracao_id, ws, endpoint, "recebimento_indeterminado", 500
        )
        return True

    return db.transacao(operacao)
