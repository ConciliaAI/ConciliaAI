"""Serviço de relatórios mensais e exportação CSV protegida contra fórmula."""
from __future__ import annotations

import csv
import io

from .. import conciliacao, db
from ..fiscal import brl, fmt_data
from . import conciliacao_service
from .common import obter_workspace


class CsvSeguro:
    """Escreve o CSV neutralizando fórmulas: texto vindo de nota ou contrato que comece com = + - @ seria
    executado pelo Excel ao abrir a planilha (ex.: =HYPERLINK(...))."""

    def __init__(self, wr):
        self.wr = wr

    def writerow(self, linha):
        self.wr.writerow(
            ["'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for v in linha]
        )


def resumo_mensal(ws: str, mes: str = "") -> dict:
    """Números da tela Relatórios: notas conferidas no mês (pela data de emissão) e divergências por regra."""
    obter_workspace(ws)
    contagem = {
        r["m"]: r["c"]
        for r in db.q(
            """SELECT substr(data_emissao,1,7) m, COUNT(*) c FROM notas
               WHERE ws=? AND data_emissao IS NOT NULL GROUP BY m""",
            (ws,),
        )
        if r["m"]
    }
    meses = sorted(contagem, reverse=True)
    if mes not in meses:
        mes = max(meses, key=lambda m: (contagem[m], m)) if meses else ""
    por_status = {
        r["status"]: r["c"]
        for r in db.q(
            "SELECT status, COUNT(*) c FROM notas WHERE ws=? AND substr(data_emissao,1,7)=? GROUP BY status",
            (ws, mes),
        )
    }
    por_regra = {
        r["regra"]: r["c"]
        for r in db.q(
            """SELECT d.regra, COUNT(*) c FROM divergencias d JOIN notas n ON n.id=d.nota_id
               WHERE d.ws=? AND substr(n.data_emissao,1,7)=? GROUP BY d.regra""",
            (ws, mes),
        )
    }
    return {
        "meses": meses,
        "mes": mes,
        "notas": {
            "total": sum(por_status.values()),
            "sem_divergencia": por_status.get("conciliada", 0) + por_status.get("aprovada", 0),
            "com_divergencia": por_status.get("divergente", 0) + por_status.get("rejeitada", 0),
            "aguardando_contrato": por_status.get("pendente", 0),
        },
        "regras": [
            {"regra": k, "titulo": t, "severidade": s, "total": por_regra.get(k, 0)}
            for k, (t, s) in conciliacao.REGRAS.items()
        ],
    }


def gerar_csv(ws: str, tipo: str = "divergencias") -> tuple[str, str]:
    w = obter_workspace(ws)
    buf = io.StringIO()
    wr = CsvSeguro(csv.writer(buf, delimiter=";"))
    if tipo == "divergencias":
        wr.writerow(
            [
                "Nota", "Prestador", "CNPJ", "Emissão", "Valor da nota", "Contrato", "Regra", "Gravidade",
                "O que aconteceu", "Esperado", "Encontrado", "Situação", "Decidido por", "Quando", "Comentário",
            ]
        )
        for d in conciliacao_service.listar_divergencias(ws, "todas")["divergencias"]:
            wr.writerow(
                [
                    d["numero"], d["nome_prestador"] or "", d["cnpj_fmt"], fmt_data(d["data_emissao"]),
                    brl(d["valor"]), d["contrato_numero"] or "", d["titulo"], d["severidade"],
                    d["mensagem"], d["esperado"] or "", d["encontrado"] or "", d["status"],
                    d["decidido_por"] or "", d["decidido_em"] or "", d["comentario"] or "",
                ]
            )
    elif tipo == "notas":
        wr.writerow(
            [
                "Número", "Prestador", "CNPJ", "Emissão", "Competência", "Serviço", "Valor", "Contrato",
                "Situação", "Divergências abertas", "Origem", "Observação",
            ]
        )
        for n in conciliacao_service.listar_notas(ws):
            wr.writerow(
                [
                    n["numero"], n["nome_prestador"] or "", n["cnpj_fmt"], fmt_data(n["data_emissao"]),
                    n["competencia"] or "", n["descricao"] or "", brl(n["valor"]), n["contrato_numero"] or "",
                    n["status"], n["abertas"], "XML" if n["origem"] == "xml" else "PDF", n["observacao"] or "",
                ]
            )
    elif tipo == "fornecedores":
        wr.writerow(
            [
                "Fornecedor", "CNPJ", "Contratos", "Notas", "Total faturado",
                "Divergências abertas", "Rejeitadas", "Última nota",
            ]
        )
        for f in conciliacao_service.listar_fornecedores(ws):
            wr.writerow(
                [
                    f["nome"] or "", f["cnpj_fmt"], f["contratos"], f["notas"],
                    brl(f["faturado"]), f["abertas"], f["rejeitadas"], fmt_data(f["ultima"]),
                ]
            )
    elif tipo == "avisos":
        wr.writerow(["Quando", "Quem gerou", "Para", "Assunto", "Mensagem"])
        for a in db.q("SELECT * FROM avisos WHERE ws=? ORDER BY id", (ws,)):
            wr.writerow([a["quando"], a["usuario"], a["para"] or "(sem e-mail)", a["assunto"], a["corpo"]])
    elif tipo == "trilha":
        wr.writerow(["Quando", "Quem", "O que fez"])
        for t in db.q("SELECT * FROM trilha WHERE ws=? ORDER BY id", (ws,)):
            wr.writerow([t["quando"], t["usuario"], t["texto"]])
    elif tipo == "acessos":
        wr.writerow(["Quando", "Quem", "Login", "O que foi visto", "Motivo"])
        for a in db.q("SELECT * FROM acessos WHERE ws=? ORDER BY id", (ws,)):
            wr.writerow(
                [
                    a["quando"], a.get("usuario") or "", a.get("login") or "",
                    a.get("recurso") or f"documento:{a['doc_id']}", a["motivo"],
                ]
            )
    else:
        wr.writerow(["Documento", "Envio", "Tipo", "Empresa", "Páginas", "Confiança", "Situação", "Decisão humana"])
        for d in db.q("SELECT * FROM docs WHERE ws=? ORDER BY id", (ws,)):
            wr.writerow(
                [
                    d["id"], d["envio_id"], d["tipo"], d["empresa"] or "",
                    f"{d['pag_ini']}-{d['pag_fim']}", d["conf"], d["status"], d["decisao"] or "",
                ]
            )
    nome = f"concilia-{w['id']}-{tipo}.csv"
    return "\ufeff" + buf.getvalue(), nome
