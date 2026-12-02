"""Serviço de ingestão e controle de ciclo de vida de envios."""
from __future__ import annotations

from .. import db, pipeline
from ..core.errors import DomainValidationError, ResourceNotFoundError
from ..domain.estados import pode_cancelar_envio
from .common import cats_protegidas, doc_publico, obter_workspace, parse_json, verificar_limite_documentos
from .runtime import acordar_trabalhador


def criar_envio_web(
    ws: str,
    usuario: dict,
    dados_arquivos: list[tuple[str, bytes]],
    origem: str = "",
) -> dict:
    obter_workspace(ws)
    verificar_limite_documentos(ws)
    eid = pipeline.criar_envio(
        ws,
        dados_arquivos,
        origem or f"Enviado por {usuario['nome']}",
        usuario=usuario["usuario"],
    )
    acordar_trabalhador()
    return db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)


def listar_envios(ws: str) -> list[dict]:
    return db.q(
        """SELECT e.*, (SELECT COUNT(*) FROM docs d WHERE d.envio_id=e.id) documentos,
                  (SELECT COUNT(*) FROM docs d WHERE d.envio_id=e.id AND d.status='revisao') duvidas
           FROM envios e WHERE e.ws=? ORDER BY e.id DESC""",
        (ws,),
    )


def detalhar_envio(eid: int) -> dict:
    e = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
    if not e:
        raise ResourceNotFoundError("Envio não encontrado")
    cats = cats_protegidas(e["ws"])
    pags = db.q(
        "SELECT id, n, status, tipo, conf, inicio, sinais, doc_id, motor, fonte_texto "
        "FROM paginas WHERE envio_id=? ORDER BY n",
        (eid,),
    )
    for p in pags:
        p["sinais"] = parse_json(p["sinais"], [])
    docs = [doc_publico(d, cats) for d in db.q("SELECT * FROM docs WHERE envio_id=? ORDER BY pag_ini", (eid,))]
    notas = db.q(
        "SELECT id, numero, nome_prestador, cnpj_prestador, valor, status, origem FROM notas WHERE envio_id=? ORDER BY id",
        (eid,),
    )
    fiscais = db.q(
        """SELECT id, modelo, tipo, numero, chave, emissor, criado_em
           FROM documentos_fiscais WHERE envio_id=? ORDER BY id""",
        (eid,),
    )
    return {
        "envio": e,
        "paginas": pags,
        "docs": docs,
        "notas": notas,
        "fiscais": fiscais,
        "eventos": db.q("SELECT * FROM eventos WHERE envio_id=? ORDER BY id", (eid,)),
    }


def pausar_envio(eid: int) -> dict:
    db.x("UPDATE envios SET status='pausado' WHERE id=? AND status IN ('fila','processando')", (eid,))
    return {"ok": True}


def retomar_envio(eid: int, nome_usuario: str) -> dict:
    ok = pipeline.retomar_envio(eid, f"Retomado por {nome_usuario}")
    acordar_trabalhador()
    return {"ok": ok}


def cancelar_envio(eid: int, nome_usuario: str) -> dict:
    def _cancelar(_conn):
        e = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
        if not e:
            raise ResourceNotFoundError("Envio não encontrado")
        if not pode_cancelar_envio(e["status"]):
            raise DomainValidationError("Este envio já terminou e não pode ser cancelado.")
        if db.alterar(
            "UPDATE envios SET status='cancelado', terminado_em=? WHERE id=? AND status IN ('fila','processando','pausado','falhou')",
            (db.agora(), eid),
        ) != 1:
            raise DomainValidationError("Este envio já terminou e não pode ser cancelado.")
        # O envio cancelado não vira documentos: libera os arquivos para poderem ser reenviados.
        db.x("DELETE FROM arquivos WHERE envio_id=?", (eid,))
        db.evento(eid, f"Cancelado por {nome_usuario} na página {e['feitas'] + 1}.")
        return {"ok": True}

    return db.transacao(_cancelar)


def simular_falha(eid: int) -> dict:
    db.x("UPDATE envios SET falha_simulada=1 WHERE id=?", (eid,))
    return {"ok": True}
