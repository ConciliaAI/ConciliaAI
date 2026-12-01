"""Serviço de gestão de workspaces (clientes), resumos, notificações e configurações."""
from __future__ import annotations

import json

from .. import conciliacao, config, db, ia, notificacoes, seed
from ..core.errors import DomainValidationError
from ..domain.conciliacao import REGRAS
from ..domain.shared import cnpj_valido, normalizar_texto, so_digitos
from .common import obter_workspace


def cadastrar_cliente(conta_id: str, corpo: dict) -> dict:
    nome = (corpo.get("nome") or "").strip()
    if len(nome) < 2:
        raise DomainValidationError("Informe o nome da empresa.")
    cnpj = so_digitos(corpo.get("cnpj")) or None
    if cnpj and not cnpj_valido(cnpj):
        raise DomainValidationError("CNPJ inválido. Confira os 14 números ou deixe em branco.")
    if cnpj and db.q("SELECT 1 FROM workspaces WHERE cnpj=? AND conta_id=?", (cnpj, conta_id)):
        raise DomainValidationError("Já existe um workspace com esse CNPJ.")
    wid = seed.criar_cliente(nome, (corpo.get("setor") or "").strip(), cnpj, conta_id=conta_id)
    return db.q("SELECT * FROM workspaces WHERE id=?", (wid,), um=True)


def obter_resumo(ws: str) -> dict:
    obter_workspace(ws)

    def conta(sql, args=()):
        return db.q(sql, (ws, *args), um=True)["c"]

    notas = conta("SELECT COUNT(*) c FROM notas WHERE ws=?")
    por_status = {
        r["status"]: r["c"]
        for r in db.q("SELECT status, COUNT(*) c FROM notas WHERE ws=? GROUP BY status", (ws,))
    }
    valor_total = db.q("SELECT COALESCE(SUM(valor),0) v FROM notas WHERE ws=?", (ws,), um=True)["v"]
    em_risco = db.q(
        "SELECT COALESCE(SUM(valor),0) v FROM notas WHERE ws=? AND status IN ('divergente','rejeitada')",
        (ws,),
        um=True,
    )["v"]
    abertas = db.q(
        """SELECT d.*, n.numero, n.nome_prestador, n.cnpj_prestador, n.valor FROM divergencias d
           JOIN notas n ON n.id=d.nota_id WHERE d.ws=? AND d.status='aberta'
           ORDER BY CASE d.severidade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 ELSE 2 END, d.id LIMIT 6""",
        (ws,),
    )
    for d in abertas:
        d["titulo"] = REGRAS[d["regra"]][0]
    pend = conta("SELECT COUNT(*) c FROM docs WHERE ws=? AND status='revisao'")
    ativo = db.q(
        "SELECT * FROM envios WHERE ws=? AND status IN ('fila','processando','pausado','falhou') ORDER BY id DESC LIMIT 1",
        (ws,),
        um=True,
    )
    return {
        "notas": notas,
        "conciliadas": por_status.get("conciliada", 0) + por_status.get("aprovada", 0),
        "divergentes": por_status.get("divergente", 0),
        "rejeitadas": por_status.get("rejeitada", 0),
        "div_abertas": conta("SELECT COUNT(*) c FROM divergencias WHERE ws=? AND status='aberta'"),
        "valor_total": valor_total,
        "valor_risco": em_risco,
        "contratos": conta("SELECT COUNT(*) c FROM contratos WHERE ws=?"),
        "fornecedores": conta("SELECT COUNT(*) c FROM fornecedores WHERE ws=?"),
        "pendencias": pend,
        "ativo": ativo,
        "alertas": abertas,
        "envios": db.q("SELECT * FROM envios WHERE ws=? ORDER BY id DESC LIMIT 5", (ws,)),
    }


def obter_visao(ws: str) -> dict:
    """Números das 5 etapas: ingestão, identificação, classificação, validação e disponibilização."""
    obter_workspace(ws)

    def um(sql, args=()):
        return db.q(sql, (ws, *args), um=True)["c"] or 0

    tipos = db.q("SELECT tipo, COUNT(*) c FROM docs WHERE ws=? GROUP BY tipo ORDER BY c DESC", (ws,))
    docs = um("SELECT COUNT(*) c FROM docs WHERE ws=?")
    auto = um("SELECT COUNT(*) c FROM docs WHERE ws=? AND status='confirmado' AND decisao IS NULL")
    return {
        "envios": um("SELECT COUNT(*) c FROM envios WHERE ws=?"),
        "arquivos": um("SELECT COUNT(*) c FROM arquivos WHERE ws=?"),
        "paginas": um("SELECT COALESCE(SUM(feitas),0) c FROM envios WHERE ws=?"),
        "documentos": docs,
        "tipos": tipos,
        "automaticos": auto,
        "pct_auto": round(100 * auto / docs) if docs else None,
        "revisao": um("SELECT COUNT(*) c FROM docs WHERE ws=? AND status='revisao'"),
        "decididos": um("SELECT COUNT(*) c FROM docs WHERE ws=? AND decisao IS NOT NULL"),
        "prontos": um("SELECT COUNT(*) c FROM docs WHERE ws=? AND status='confirmado'"),
        "retomadas": um("SELECT COALESCE(SUM(retomadas),0) c FROM envios WHERE ws=?"),
        "ativos": db.q(
            "SELECT * FROM envios WHERE ws=? AND status IN ('fila','processando','pausado','falhou','recebendo') ORDER BY id DESC",
            (ws,),
        ),
        "recentes": db.q("SELECT * FROM envios WHERE ws=? ORDER BY id DESC LIMIT 5", (ws,)),
    }


def obter_contagens(ws: str) -> dict:
    return {
        "pendencias": db.q("SELECT COUNT(*) c FROM docs WHERE ws=? AND status='revisao'", (ws,), um=True)["c"],
        "divergencias": db.q("SELECT COUNT(*) c FROM divergencias WHERE ws=? AND status='aberta'", (ws,), um=True)["c"],
    }


def listar_notificacoes(ws: str) -> dict:
    obter_workspace(ws)
    return notificacoes.listar(ws)


def ler_config(ws: str) -> dict:
    obter_workspace(ws)
    return {
        "config": db.get_config(ws),
        "tipos": db.tipos_ws(ws),
        "claude_configurado": config.ia_configurada(),
        "modelo": ia.resumo(),
        "ias": ia.estado(),
        "acessos": db.q("SELECT COUNT(*) c FROM acessos WHERE ws=?", (ws,), um=True)["c"],
    }


def salvar_config(ws: str, corpo: dict) -> dict:
    obter_workspace(ws)
    for k, v in corpo.items():
        if k == "usar_claude":  # o que fica escondido não é configurável (db.get_config)
            db.set_config(ws, k, "1" if v in (True, 1, "1") else "0")
        elif k in ("limiar", "tolerancia"):
            try:
                n = float(str(v).replace(",", "."))
            except (TypeError, ValueError):
                raise DomainValidationError(f"Valor inválido para {k}: use um número.") from None
            if k == "limiar":
                db.set_config(ws, k, max(40, min(99, int(n))))
            else:
                db.set_config(ws, k, max(0.0, min(20.0, n)))
    if "tolerancia" in corpo:
        conciliacao.conciliar(ws)
    return db.get_config(ws)


def criar_tipo_documento(ws: str, corpo: dict) -> dict:
    obter_workspace(ws)
    nome = (corpo.get("nome") or "").strip()
    if len(nome) < 2:
        raise DomainValidationError("Dê um nome ao tipo de documento.")
    if db.q("SELECT 1 FROM tipos WHERE ws=? AND lower(nome)=lower(?)", (ws, nome)):
        raise DomainValidationError("Esse tipo já existe neste cliente.")
    titulos = [normalizar_texto(t.strip()) for t in (corpo.get("titulos") or "").split(",") if t.strip()]
    palavras = [normalizar_texto(t.strip()) for t in (corpo.get("palavras") or "").split(",") if t.strip()]
    if not titulos and not palavras:
        raise DomainValidationError("Informe pelo menos um título ou palavra típica do documento.")
    db.x(
        "INSERT INTO tipos(ws, nome, titulos, palavras, exigido) VALUES(?,?,?,?,?)",
        (ws, nome, json.dumps(titulos), json.dumps(palavras), 0),
    )
    return {"ok": True}
