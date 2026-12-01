"""Serviço de conciliação, divergências, notas, contratos, aditivos e fornecedores."""
from __future__ import annotations

from .. import conciliacao, db, fiscal, originais
from ..core.errors import DomainValidationError, ResourceNotFoundError
from ..fiscal import brl, fmt_cnpj, fmt_data
from .common import (
    formatar_anexo,
    nota_publica,
    obter_workspace,
    parse_json,
    registrar_acesso_original,
)


def listar_divergencias(ws: str, status: str = "aberta") -> dict:
    obter_workspace(ws)
    filtro = "" if status == "todas" else "AND d.status=?"
    args = (ws,) if status == "todas" else (ws, status)
    itens = db.q(
        f"""SELECT d.*, n.numero, n.nome_prestador, n.cnpj_prestador, n.valor, n.data_emissao, n.descricao,
                   n.origem, n.doc_id nota_doc_id, c.numero contrato_numero, c.objeto, c.valor_mensal, c.vigencia_inicio,
                   c.vigencia_fim, c.doc_id contrato_doc_id,
                   (SELECT MAX(quando) FROM avisos a WHERE a.divergencia_id=d.id) avisado_em
            FROM divergencias d JOIN notas n ON n.id=d.nota_id LEFT JOIN contratos c ON c.id=d.contrato_id
            WHERE d.ws=? {filtro}
            ORDER BY CASE d.status WHEN 'aberta' THEN 0 ELSE 1 END,
                     CASE d.severidade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 ELSE 2 END, d.id""",
        args,
    )
    for d in itens:
        d["titulo"] = conciliacao.REGRAS[d["regra"]][0]
        d["cnpj_fmt"] = fmt_cnpj(d["cnpj_prestador"])
    contagem = {
        r["status"]: r["c"]
        for r in db.q("SELECT status, COUNT(*) c FROM divergencias WHERE ws=? GROUP BY status", (ws,))
    }
    return {"divergencias": itens, "contagem": contagem}


def decidir_divergencia(usuario: dict, did: int, corpo: dict) -> dict:
    acao = corpo.get("acao")
    comentario = (corpo.get("comentario") or "").strip()
    if acao == "rejeitar" and len(comentario) < 3:
        raise DomainValidationError("Escreva o motivo da rejeição. Ele vai para o relatório do fornecedor.")
    r = conciliacao.decidir(did, acao, comentario, usuario["nome"])
    r["msg"] = {
        "aprovada": "Aprovada. A nota segue para pagamento.",
        "rejeitada": "Rejeitada. Fica registrada para cobrar o fornecedor.",
        "aberta": "Reaberta. Voltou para a fila.",
    }[r["status"]]
    return r


def gerar_aviso_fornecedor(usuario: dict, did: int) -> dict:
    """Monta o aviso ao fornecedor com a divergência e registra que foi gerado."""
    d = db.q(
        """SELECT d.*, n.numero, n.data_emissao, n.valor, n.nome_prestador, w.nome cliente,
                  f.nome forn_nome, f.email, f.responsavel
           FROM divergencias d JOIN notas n ON n.id=d.nota_id JOIN workspaces w ON w.id=d.ws
           LEFT JOIN fornecedores f ON f.id=d.fornecedor_id WHERE d.id=?""",
        (did,),
        um=True,
    )
    if not d:
        raise ResourceNotFoundError("Divergência não encontrada")
    titulo = conciliacao.REGRAS[d["regra"]][0]
    nome = d["forn_nome"] or d["nome_prestador"] or "fornecedor"
    assunto = f"Nota fiscal {d['numero']}: {titulo.lower()} ({d['cliente']})"
    linhas = [
        f"Olá, {nome}.",
        "",
        f"Na conferência da nota fiscal nº {d['numero']}, emitida em {fmt_data(d['data_emissao'])} no valor de {brl(d['valor'])}, "
        f"encontramos o seguinte: {d['mensagem']}",
        "",
        f"O contrato prevê: {d['esperado'] or '—'}",
        f"A nota apresenta: {d['encontrado'] or '—'}",
    ]
    if d["comentario"]:
        linhas += ["", f"Observação da nossa equipe: {d['comentario']}"]
    linhas += [
        "",
        "Pedimos que envie a nota corrigida ou a justificativa (por exemplo, o aditivo assinado) respondendo este e-mail.",
        "",
        "Atenciosamente,",
        f"{usuario['nome']}, equipe Bernhoeft, em nome de {d['cliente']}",
    ]
    corpo = "\n".join(linhas)
    db.x(
        "INSERT INTO avisos(ws, divergencia_id, nota_id, fornecedor_id, para, assunto, corpo, usuario, quando) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (d["ws"], did, d["nota_id"], d["fornecedor_id"], d["email"], assunto, corpo, usuario["nome"], db.agora()),
    )
    db.trilha(d["ws"], usuario["nome"], f"gerou aviso ao fornecedor {nome} sobre a nota {d['numero']} ({titulo})")
    return {
        "para": d["email"],
        "assunto": assunto,
        "corpo": corpo,
        "responsavel": d["responsavel"],
        "msg": (
            "Aviso pronto. Copie ou abra no seu e-mail para enviar."
            if d["email"]
            else "Aviso pronto, mas o fornecedor não tem e-mail cadastrado. Cadastre em Fornecedores."
        ),
    }


def listar_notas(ws: str) -> list[dict]:
    obter_workspace(ws)
    itens = db.q(
        """SELECT n.*, c.numero contrato_numero,
                  (SELECT COUNT(*) FROM divergencias d WHERE d.nota_id=n.id AND d.status='aberta') abertas
           FROM notas n LEFT JOIN contratos c ON c.id=n.contrato_id WHERE n.ws=?
           ORDER BY n.data_emissao DESC, n.id DESC""",
        (ws,),
    )
    return [nota_publica(n) for n in itens]


def detalhar_nota(nid: int) -> dict:
    n = db.q("SELECT * FROM notas WHERE id=?", (nid,), um=True)
    if not n:
        raise ResourceNotFoundError("Nota não encontrada")
    out = nota_publica(n)
    out["tem_xml"] = bool(n["privado"] or n["xml"])
    out["contrato"] = (
        db.q("SELECT * FROM contratos WHERE id=?", (n["contrato_id"],), um=True)
        if n["contrato_id"]
        else None
    )
    out["aditivos"] = []
    if out["contrato"]:
        out["contrato"]["cnpj_fmt"] = fmt_cnpj(out["contrato"]["cnpj_prestador"])
        out["aditivos"] = conciliacao._aditivos_do_contrato(
            out["contrato"],
            db.q("SELECT * FROM aditivos WHERE ws=?", (n["ws"],)),
        )
    out["divergencias"] = db.q("SELECT * FROM divergencias WHERE nota_id=? ORDER BY id", (nid,))
    for d in out["divergencias"]:
        d["titulo"] = conciliacao.REGRAS[d["regra"]][0]
    return out


def obter_xml_nota(usuario: dict, nid: int, motivo) -> tuple[str, str]:
    n = db.q("SELECT id, ws, numero, xml, privado FROM notas WHERE id=?", (nid,), um=True)
    if not n:
        raise ResourceNotFoundError("Não encontrado.")
    if not (n["privado"] or n["xml"]):
        raise ResourceNotFoundError("Esta nota não veio por XML")
    registrar_acesso_original(usuario, n["ws"], motivo, f"xml da nota:{nid}")
    return originais.abrir("notas", n)["xml"], formatar_anexo(f"NFSe-{n['numero']}.xml")


def listar_contratos(ws: str) -> dict:
    obter_workspace(ws)
    aditivos = db.q("SELECT * FROM aditivos WHERE ws=?", (ws,))
    itens = db.q(
        """SELECT c.*, (SELECT COUNT(*) FROM notas n WHERE n.contrato_id=c.id) notas,
                  (SELECT COALESCE(SUM(valor),0) FROM notas n WHERE n.contrato_id=c.id) faturado,
                  (SELECT COUNT(*) FROM divergencias d WHERE d.contrato_id=c.id AND d.status='aberta') abertas
           FROM contratos c WHERE c.ws=? ORDER BY c.nome_prestador, c.numero""",
        (ws,),
    )
    for c in itens:
        c["cnpj_fmt"] = fmt_cnpj(c["cnpj_prestador"])
        c["aditivos"] = conciliacao._aditivos_do_contrato(c, aditivos)
    soltos = [a for a in aditivos if not any(a in c["aditivos"] for c in itens)]
    return {"contratos": itens, "aditivos_sem_contrato": soltos}


def listar_fornecedores(ws: str) -> list[dict]:
    obter_workspace(ws)
    itens = db.q(
        """SELECT f.*, (SELECT COUNT(*) FROM contratos c WHERE c.fornecedor_id=f.id) contratos,
                  (SELECT COUNT(*) FROM notas n WHERE n.fornecedor_id=f.id) notas,
                  (SELECT COALESCE(SUM(valor),0) FROM notas n WHERE n.fornecedor_id=f.id) faturado,
                  (SELECT COUNT(*) FROM divergencias d WHERE d.fornecedor_id=f.id AND d.status='aberta') abertas,
                  (SELECT COUNT(*) FROM divergencias d WHERE d.fornecedor_id=f.id AND d.status='rejeitada') rejeitadas,
                  (SELECT MAX(data_emissao) FROM notas n WHERE n.fornecedor_id=f.id) ultima
           FROM fornecedores f WHERE f.ws=? ORDER BY abertas DESC, f.nome""",
        (ws,),
    )
    # Contrato em "Dúvidas da leitura": extraído em memória se ainda não persistido, sem escrita em GET.
    em_duvida = {}
    for d in db.q(
        "SELECT id, envio_id, pag_ini, pag_fim, dados FROM docs WHERE ws=? AND status='revisao' AND tipo=?",
        (ws, fiscal.TIPO_CONTRATO),
    ):
        if d["dados"] is None:
            pags = originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
            texto = "\n".join(p["texto"] or "" for p in pags)
            cnpj = fiscal.extrair_local(fiscal.TIPO_CONTRATO, texto).get("cnpj_prestador")
        else:
            cnpj = (parse_json(d["dados"], {}) or {}).get("campos", {}).get("cnpj_prestador")
        if cnpj:
            em_duvida[cnpj] = d["id"]
    for f in itens:
        f["cnpj_fmt"] = fmt_cnpj(f["cnpj"])
        f["contrato_em_duvida"] = em_duvida.get(f["cnpj"])
    return itens


def cadastrar_fornecedor(ws: str, corpo: dict) -> dict:
    obter_workspace(ws)
    cnpj = fiscal.so_digitos(corpo.get("cnpj"))
    if not fiscal.cnpj_valido(cnpj):
        raise DomainValidationError("CNPJ inválido. Confira os 14 números.")
    nome = (corpo.get("nome") or "").strip()
    if len(nome) < 2:
        raise DomainValidationError("Informe a razão social do fornecedor.")
    campos = {k: (corpo.get(k) or "").strip() or None for k in ("email", "telefone", "responsavel")}

    def _gravar(_conn):
        atual = db.q("SELECT id FROM fornecedores WHERE ws=? AND cnpj=?", (ws, cnpj), um=True)
        if atual:
            db.x(
                "UPDATE fornecedores SET nome=?, email=?, telefone=?, responsavel=? WHERE id=?",
                (nome, campos["email"], campos["telefone"], campos["responsavel"], atual["id"]),
            )
            return {"ok": True, "msg": f"{nome} atualizado."}
        db.x(
            """INSERT INTO fornecedores(ws, cnpj, nome, email, telefone, responsavel, cadastro, criado_em)
               VALUES(?,?,?,?,?,?, 'manual', ?)
               ON CONFLICT(ws, cnpj) DO UPDATE SET
                 nome=excluded.nome, email=excluded.email,
                 telefone=excluded.telefone, responsavel=excluded.responsavel""",
            (ws, cnpj, nome, campos["email"], campos["telefone"], campos["responsavel"], db.agora()),
        )
        return {"ok": True, "msg": f"{nome} cadastrado. As notas e contratos com este CNPJ entram aqui."}

    return db.transacao(_gravar)


def reconciliar_workspace(ws: str) -> dict:
    obter_workspace(ws)
    return conciliacao.conciliar(ws)
