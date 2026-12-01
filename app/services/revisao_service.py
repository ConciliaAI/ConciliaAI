"""Serviço de revisão humana de documentos, fronteiras, subtipos e reprocessamento."""
from __future__ import annotations

import io
import json

from .. import analise, arquivos as armazenamento, conciliacao, danfe, db, originais, pipeline, protecao_ia
from ..classificacao_subtipos import ROTULOS_SUBTIPOS, SUBTIPOS
from ..core.errors import DomainValidationError
from .common import cats_protegidas, conhecidos_do_doc, doc_publico, obter_doc, parse_json


def listar_pendencias(ws: str) -> dict:
    cats = cats_protegidas(ws)
    out = []
    for d in db.q(
        "SELECT * FROM docs WHERE ws=? AND (status='revisao' OR (subtipo_revisao=1 AND subtipo_manual=0)) ORDER BY id",
        (ws,),
    ):
        doc = doc_publico(d, cats, com_paginas=True)
        # Mostra uma página antes e uma depois para decidir fronteiras.
        doc["vizinhas"] = db.q(
            "SELECT id, n, tipo, doc_id FROM paginas WHERE envio_id=? AND n IN (?,?) ORDER BY n",
            (d["envio_id"], d["pag_ini"] - 1, d["pag_fim"] + 1),
        )
        out.append(doc)
    tipos = [t["nome"] for t in db.tipos_ws(ws)]
    return {
        "pendencias": out,
        "tipos": tipos,
        "subtipos": ROTULOS_SUBTIPOS,
        "limiar": int(db.get_config(ws)["limiar"]),
    }


def limpar_extraidos(did: int) -> None:
    """Tira da conferência o que foi lido deste documento: notas em PDF (e suas divergências), contratos e
    aditivos. Notas vindas do XML continuam, só perdem o vínculo com o PDF."""
    for nota in db.q("SELECT id FROM notas WHERE doc_id=? AND origem='pdf'", (did,)):
        db.x("DELETE FROM divergencias WHERE nota_id=?", (nota["id"],))
        db.x("DELETE FROM notas WHERE id=?", (nota["id"],))
    db.x("UPDATE notas SET doc_id=NULL WHERE doc_id=?", (did,))
    db.x("DELETE FROM contratos WHERE doc_id=?", (did,))
    db.x("DELETE FROM aditivos WHERE doc_id=?", (did,))


def decidir_documento(did: int, corpo: dict) -> dict:
    d = obter_doc(did)
    acao = corpo.get("acao")
    agora = db.agora()
    if acao == "corrigir_subtipo":
        subtipo = corpo.get("subtipo")
        if subtipo not in SUBTIPOS:
            raise DomainValidationError("Subtipo inválido")
        db.x(
            """UPDATE docs SET subtipo=?, subtipo_pontos=NULL, subtipo_evidencias=?,
               subtipo_alternativas='[]', subtipo_revisao=0, subtipo_manual=1
               WHERE id=?""",
            (subtipo, json.dumps(["Subtipo corrigido por revisão humana"], ensure_ascii=False), did),
        )
        return {"ok": True, "msg": f"Subtipo registrado: {ROTULOS_SUBTIPOS[subtipo]}."}
    if acao == "confirmar":
        tipo = corpo.get("tipo") or d["tipo"]
        if tipo != d["tipo"]:
            limpar_extraidos(did)
        db.x(
            "UPDATE docs SET tipo=?, status='confirmado', decisao=?, decidido_em=?, dados=NULL WHERE id=?",
            (tipo, f"Confirmado como {tipo}", agora, did),
        )
        if tipo != d["tipo"]:
            pipeline.atualizar_subtipo(did, forcar=True)
        pipeline.aprender(d["ws"], tipo, did)
        return {"ok": True, "msg": f"Confirmado como {tipo}."}
    if acao == "dividir":
        n = int(corpo.get("pagina", 0))
        if not (d["pag_ini"] < n <= d["pag_fim"]):
            raise DomainValidationError("Escolha uma página do meio do documento para começar o novo.")
        p = originais.abrir(
            "paginas",
            db.q("SELECT * FROM paginas WHERE envio_id=? AND n=?", (d["envio_id"], n), um=True),
        )
        original = originais.abrir("docs", d)
        db.x("UPDATE paginas SET inicio=1 WHERE id=?", (p["id"],))
        db.x(
            "UPDATE docs SET pag_fim=?, status='confirmado', decisao=?, decidido_em=?, dados=NULL WHERE id=?",
            (n - 1, f"Dividido na página {n}", agora, did),
        )
        tipo_novo = corpo.get("tipo") or p["tipo"] or d["tipo"]
        novo = originais.inserir(
            "docs",
            {
                "envio_id": d["envio_id"],
                "ws": d["ws"],
                "tipo": tipo_novo,
                "conf": p["conf"],
                "pag_ini": n,
                "pag_fim": d["pag_fim"],
                "empresa": p["empresa"] or d["empresa"],
                "status": "confirmado",
                "duvida": "tipo",
                "motivo": f"página {n}",
                "sinais": p["sinais"],
                "candidatos": p["candidatos"],
                "criado_em": agora,
                "decidido_em": agora,
                "decisao": f"Separado do documento #{did}",
            },
            {
                "pessoa": p["pessoa"] or original["pessoa"],
                "cpf": p["cpf"] or original["cpf"],
                "sensiveis": p["sensiveis"],
            },
        )
        pipeline.reindexar_doc(did)
        pipeline.reindexar_doc(novo)
        return {"ok": True, "msg": f"Pronto. Virou dois documentos, o segundo começa na página {n}."}
    if acao == "juntar":
        ant = db.q(
            "SELECT * FROM docs WHERE envio_id=? AND pag_fim=?",
            (d["envio_id"], d["pag_ini"] - 1),
            um=True,
        )
        if not ant:
            raise DomainValidationError("Não há documento anterior para juntar.")
        db.x("UPDATE paginas SET inicio=0 WHERE envio_id=? AND n=?", (d["envio_id"], d["pag_ini"]))
        db.x(
            "UPDATE docs SET pag_fim=?, status='confirmado', decisao=?, decidido_em=?, dados=NULL WHERE id=?",
            (d["pag_fim"], f"Juntado com as páginas {d['pag_ini']}–{d['pag_fim']}", agora, ant["id"]),
        )
        limpar_extraidos(did)
        db.x("DELETE FROM busca WHERE doc_id=?", (did,))
        db.x("DELETE FROM docs WHERE id=?", (did,))
        pipeline.reindexar_doc(ant["id"])
        return {"ok": True, "msg": "Pronto. Juntado ao documento anterior."}
    if acao == "pedir":
        db.x(
            "UPDATE docs SET status='aguardando', decisao=?, decidido_em=? WHERE id=?",
            ("Nova cópia pedida", agora, did),
        )
        return {"ok": True, "msg": "Pedido registrado. O documento fica aguardando a nova cópia."}
    if acao == "reprocessar":
        e = db.q("SELECT * FROM envios WHERE id=?", (d["envio_id"],), um=True)
        cfg = db.get_config(e["ws"])
        tipos = db.tipos_ws(e["ws"])
        ex = db.q("SELECT * FROM exemplos WHERE ws=?", (e["ws"],))
        pags = originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
        conhecidos = conhecidos_do_doc(did)
        confs, primeira = [], None
        for p in pags:
            anterior = originais.pagina_anterior(d["envio_id"], p["n"])
            png = armazenamento.ler(p["img"]) if p["img"] else None
            r = analise.analisar(
                io.BytesIO(png) if png else "",
                p["texto"],
                tipos,
                anterior,
                ex,
                cfg.get("usar_claude") == "1",
                parse_json(p["linhas"], []),
                str(d["envio_id"]),
                protecao_ia.conhecidos_do_envio(d["envio_id"]),
            )
            r["sinais"] = [originais.mascarar(s, conhecidos) for s in r["sinais"]]
            db.x(
                "UPDATE paginas SET tipo=?, conf=?, sinais=?, candidatos=?, motor=? WHERE id=?",
                (
                    r["tipo"],
                    r["conf"],
                    json.dumps(r["sinais"], ensure_ascii=False),
                    json.dumps(r["candidatos"], ensure_ascii=False),
                    r["motor"],
                    p["id"],
                ),
            )
            confs.append(r["conf"])
            primeira = primeira or r
        conf = min(confs)
        status = "revisao" if conf < int(cfg["limiar"]) else "confirmado"
        db.x(
            "UPDATE docs SET tipo=?, conf=?, status=?, sinais=?, candidatos=?, decisao=?, dados=NULL WHERE id=?",
            (
                primeira["tipo"],
                conf,
                status,
                json.dumps(primeira["sinais"], ensure_ascii=False),
                json.dumps(primeira["candidatos"], ensure_ascii=False),
                "Reprocessado",
                did,
            ),
        )
        pipeline.atualizar_subtipo(did)
        msg = (
            "Reprocessado. Continua precisando de você."
            if status == "revisao"
            else f"Reprocessado: {primeira['tipo']}, confiança {conf}%."
        )
        return {"ok": True, "msg": msg}
    raise DomainValidationError("Ação desconhecida")


def registrar_decisao_documento(usuario: dict, did: int, corpo: dict) -> dict:
    ws = obter_doc(did)["ws"]
    resultado = decidir_documento(did, corpo)
    if corpo.get("acao") == "corrigir_subtipo":
        db.trilha(ws, usuario["nome"], f"corrigiu o subtipo do documento #{did} para {corpo.get('subtipo')}")
    if db.q("SELECT 1 FROM docs WHERE id=?", (did,)):
        db.x("UPDATE docs SET decidido_por=? WHERE id=?", (usuario["nome"], did))
    # Documento confirmado: lê os campos e refaz o cruzamento com as notas.
    for d in db.q(
        """SELECT id FROM docs WHERE ws=? AND status='confirmado'
           AND (dados IS NULL OR dados LIKE '%"provisorio": true%')""",
        (ws,),
    ):
        conciliacao.extrair_doc(d["id"])
    danfe.pendentes(ws)  # DANFE aceito na revisão (ou confirmado agora): grava a nota sem reenviar à fila
    conciliacao.conciliar(ws)
    return resultado
