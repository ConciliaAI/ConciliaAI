"""Conciliação: guarda notas, contratos e aditivos e cruza cada nota com o contrato do fornecedor.

As regras são código, não opinião da IA: cada divergência diz qual regra falhou, o valor esperado
e o valor encontrado. A IA só ajuda a ler os documentos. Quem decide é a pessoa na revisão.
"""
import json
import threading

from . import analise, db, fiscal, notificacoes, originais, protecao_ia
from .core.errors import DomainValidationError, ResourceNotFoundError
from .domain.conciliacao import (
    MAPA_REGRAS_GABARITO,
    PALAVRAS_VAZIAS,
    REGRAS,
    aditivos_do_contrato as _aditivos_do_contrato,
    avaliar_nota,
    contrato_da_nota as _contrato_da_nota,
    mesmo_servico as _mesmo_servico,
    no_periodo as _no_periodo,
    palavras_servico as _palavras,
)
from .domain.estados import resolver_status_divergencia
from .domain.monetario import texto_dinheiro
from .services import canonico_service
from .fiscal import TIPO_ADITIVO, TIPO_CONTRATO, TIPO_NOTA, brl, fmt_cnpj, fmt_data


# ------------------------------------------------------------------ cadastro
def fornecedor(ws: str, cnpj: str, nome: str | None = None) -> int | None:
    cnpj = fiscal.so_digitos(cnpj)
    if not cnpj:
        return None
    nome = originais.mascarar_empresa(nome)

    def _upsert(_conn):
        db.x(
            """INSERT INTO fornecedores(ws, cnpj, nome, criado_em)
               VALUES(?,?,?,?)
               ON CONFLICT(ws, cnpj) DO UPDATE SET
                 nome = COALESCE(NULLIF(fornecedores.nome, ''), excluded.nome)""",
            (ws, cnpj, nome, db.agora()),
        )
        return db.q("SELECT id FROM fornecedores WHERE ws=? AND cnpj=?", (ws, cnpj), um=True)["id"]

    return db.transacao(_upsert)


def salvar_nota(ws: str, n: dict, origem: str, envio_id: int | None, doc_id: int | None = None,
                xml: str | None = None) -> tuple[int, bool]:
    """Grava ou atualiza a nota. A mesma nota (prestador + número + data) enviada de novo não vira outra.
    Devolve (id, nova?)."""
    cnpj = fiscal.so_digitos(n.get("cnpj_prestador"))
    atual = None
    if n.get("chave"):
        atual = db.q("SELECT * FROM notas WHERE ws=? AND chave=?", (ws, n["chave"]), um=True)
    if not atual and n.get("data_emissao"):
        atual = db.q("SELECT * FROM notas WHERE ws=? AND cnpj_prestador=? AND numero=? AND data_emissao=?",
                     (ws, cnpj, str(n["numero"]), n["data_emissao"]), um=True)
    if not atual and not n.get("data_emissao") and n.get("valor") is not None:
        atual = db.q("SELECT * FROM notas WHERE ws=? AND cnpj_prestador=? AND numero=? AND valor=?",
                     (ws, cnpj, str(n["numero"]), n["valor"]), um=True)
    if not atual and origem == "pdf" and n.get("data_emissao") and n.get("valor") is not None:
        # PDF digitalizado com o número mal lido: se já existe o XML do mesmo prestador, data e valor, é a mesma nota.
        atual = db.q("SELECT * FROM notas WHERE ws=? AND cnpj_prestador=? AND data_emissao=? AND valor=? AND origem='xml'",
                     (ws, cnpj, n["data_emissao"], n["valor"]), um=True)
    fid = fornecedor(ws, cnpj, n.get("nome_prestador"))
    campos = {"fornecedor_id": fid, "cnpj_prestador": cnpj, "numero": str(n.get("numero")),
              "chave": n.get("chave"), "data_emissao": n.get("data_emissao"), "competencia": n.get("competencia"),
              "nome_prestador": n.get("nome_prestador"), "cnpj_tomador": fiscal.so_digitos(n.get("cnpj_tomador")) or None,
              "descricao": n.get("descricao"), "codigo_servico": n.get("codigo_servico"), "valor": n.get("valor"),
              "valor_liquido": n.get("valor_liquido"),
              "valor_decimal": texto_dinheiro(n.get("valor_decimal") if n.get("valor_decimal") is not None else n.get("valor")),
              "valor_liquido_decimal": texto_dinheiro(n.get("valor_liquido_decimal") if n.get("valor_liquido_decimal") is not None else n.get("valor_liquido")),
              "contrato_ref": n.get("contrato_ref"), "formato": n.get("formato")}
    campos = originais.campos_visiveis(campos)
    if atual:
        if atual["origem"] == "xml" and origem == "pdf":
            # O XML é a fonte oficial; o PDF só fica como evidência.
            if doc_id:
                db.x("UPDATE notas SET doc_id=COALESCE(doc_id, ?) WHERE id=?", (doc_id, atual["id"]))
            return atual["id"], False
        sets = {k: v for k, v in campos.items() if v not in (None, "")}
        sets.update({"origem": origem, "envio_id": envio_id or atual["envio_id"]})
        if doc_id:
            sets["doc_id"] = doc_id
        if xml:
            originais.atualizar("notas", atual["id"], {"xml": xml}, sets)
        else:
            db.x(f"UPDATE notas SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), atual["id"]))
        canonico_service.registrar(ws, "notas", atual["id"], campos)
        return atual["id"], False
    campos.update({"ws": ws, "origem": origem, "envio_id": envio_id, "doc_id": doc_id,
                   "status": "pendente", "criado_em": db.agora()})
    if xml:
        nid = originais.inserir("notas", campos, {"xml": xml})
    else:
        nid = db.x(f"INSERT INTO notas({', '.join(campos)}) VALUES({', '.join('?' * len(campos))})", tuple(campos.values()))
    canonico_service.registrar(ws, "notas", nid, campos)
    return nid, True


def salvar_contrato(ws: str, c: dict, doc_id: int | None, envio_id: int | None) -> int | None:
    cnpj = fiscal.so_digitos(c.get("cnpj_prestador"))
    if not cnpj:
        return None
    atual = None
    if c.get("numero"):
        atual = db.q("SELECT * FROM contratos WHERE ws=? AND cnpj_prestador=? AND numero=?", (ws, cnpj, c["numero"]), um=True)
    if not atual and doc_id:
        atual = db.q("SELECT * FROM contratos WHERE ws=? AND doc_id=?", (ws, doc_id), um=True)
    fid = fornecedor(ws, cnpj, c.get("nome_prestador"))
    campos = {"fornecedor_id": fid, "cnpj_prestador": cnpj, "numero": c.get("numero"),
              "nome_prestador": c.get("nome_prestador"), "cnpj_tomador": fiscal.so_digitos(c.get("cnpj_tomador")) or None,
              "objeto": c.get("objeto"), "valor_mensal": c.get("valor_mensal"), "valor_total": c.get("valor_total"),
              "valor_mensal_decimal": texto_dinheiro(c.get("valor_mensal")),
              "valor_total_decimal": texto_dinheiro(c.get("valor_total")),
              "vigencia_inicio": c.get("vigencia_inicio"), "vigencia_fim": c.get("vigencia_fim"),
              "doc_id": doc_id, "envio_id": envio_id}
    campos = originais.campos_visiveis(campos)
    if atual:
        sets = {k: v for k, v in campos.items() if v not in (None, "")}
        db.x(f"UPDATE contratos SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), atual["id"]))
        canonico_service.registrar(ws, "contratos", atual["id"], campos)
        return atual["id"]
    campos.update({"ws": ws, "criado_em": db.agora()})
    cid = db.x(f"INSERT INTO contratos({', '.join(campos)}) VALUES({', '.join('?' * len(campos))})", tuple(campos.values()))
    canonico_service.registrar(ws, "contratos", cid, campos)
    return cid


def salvar_aditivo(ws: str, a: dict, doc_id: int | None, envio_id: int | None) -> int | None:
    if not (a.get("numero") or a.get("contrato_ref")):
        return None
    atual = db.q("SELECT * FROM aditivos WHERE ws=? AND numero IS ? AND contrato_ref IS ?",
                 (ws, a.get("numero"), a.get("contrato_ref")), um=True)
    campos = {"numero": a.get("numero"), "contrato_ref": a.get("contrato_ref"),
              "cnpj_prestador": fiscal.so_digitos(a.get("cnpj_prestador")) or None,
              "valor_adicional": a.get("valor_adicional"),
              "valor_adicional_decimal": texto_dinheiro(a.get("valor_adicional")),
              "vigencia_inicio": a.get("vigencia_inicio"),
              "vigencia_fim": a.get("vigencia_fim"), "doc_id": doc_id, "envio_id": envio_id}
    if atual:
        sets = {k: v for k, v in campos.items() if v not in (None, "")}
        db.x(f"UPDATE aditivos SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), atual["id"]))
        canonico_service.registrar(ws, "aditivos", atual["id"], campos)
        return atual["id"]
    campos.update({"ws": ws, "criado_em": db.agora()})
    aid = db.x(f"INSERT INTO aditivos({', '.join(campos)}) VALUES({', '.join('?' * len(campos))})", tuple(campos.values()))
    canonico_service.registrar(ws, "aditivos", aid, campos)
    return aid


# ----------------------------------------------------- documentos já separados
def extrair_doc(did: int) -> str | None:
    """Lê os campos de um documento confirmado (contrato, aditivo ou nota em PDF) e guarda. Devolve um aviso, se houver."""
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    if not d or d["status"] not in ("confirmado", "revisao") or d["tipo"] not in fiscal.TIPOS_FISCAIS:
        return None
    pags = originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
    texto = "\n".join(p["texto"] or "" for p in pags)
    if d["status"] == "revisao":
        # Ainda em dúvida: lê os campos só para mostrar (ex.: "contrato aguardando confirmação"), sem usar na conferência.
        dados = fiscal.extrair_local(d["tipo"], texto)
        db.x("UPDATE docs SET dados=? WHERE id=?",
             (json.dumps({"campos": originais.campos_visiveis(dados), "motor": "local", "provisorio": True},
                         ensure_ascii=False), did))
        return None
    usar = db.get_config(d["ws"]).get("usar_claude") == "1"
    aviso = None
    try:
        dados, motor = fiscal.extrair(d["tipo"], texto, usar, str(d["envio_id"]),
                                      protecao_ia.conhecidos_do_envio(d["envio_id"]) if usar else ())
    except protecao_ia.FalhaProtecao as erro:
        dados, motor = fiscal.extrair_local(d["tipo"], texto), "local"
        aviso = f"Proteção de dados: {erro}. O texto não foi enviado à IA"
        if not d["decisao"]:
            # Ninguém conferiu este documento ainda: volta para a revisão e fica fora da conferência das notas.
            db.x("UPDATE docs SET status='revisao', duvida='tipo', conf=?, motivo=?, sinais=?, dados=?, aviso=? WHERE id=?",
                 (min(d["conf"] or 0, analise.CONF_SEM_PROTECAO), "proteção de dados",
                  json.dumps([aviso], ensure_ascii=False),
                  json.dumps({"campos": originais.campos_visiveis(dados), "motor": motor, "provisorio": True},
                             ensure_ascii=False), aviso, did))
            return aviso
        aviso += "; campos lidos pela leitura local."
    if d["tipo"] == TIPO_NOTA:
        ok = dados.get("numero") and dados.get("valor") is not None and fiscal.cnpj_valido(dados.get("cnpj_prestador"))
        if ok:
            salvar_nota(d["ws"], dados, "pdf", d["envio_id"], doc_id=did)
        else:
            aviso = "Nota em PDF sem número, valor ou CNPJ legível: não entrou na conciliação. Envie o XML."
    elif d["tipo"] == TIPO_CONTRATO:
        if not salvar_contrato(d["ws"], dados, did, d["envio_id"]):
            aviso = "Contrato sem CNPJ da contratada legível: não entrou na conciliação."
    elif d["tipo"] == TIPO_ADITIVO:
        if not salvar_aditivo(d["ws"], dados, did, d["envio_id"]):
            aviso = "Aditivo sem número nem contrato de referência legíveis."
    db.x("UPDATE docs SET dados=?, aviso=? WHERE id=?",
         (json.dumps({"campos": originais.campos_visiveis(dados), "motor": motor}, ensure_ascii=False), aviso, did))
    return aviso


def extrair_envio(eid: int):
    for d in db.q("SELECT id FROM docs WHERE envio_id=? AND status IN ('confirmado','revisao')", (eid,)):
        extrair_doc(d["id"])


_conciliando = threading.Lock()
_locks_ws: dict[str, threading.Lock] = {}
_trava_locks = threading.Lock()


def _lock_ws(ws: str) -> threading.Lock:
    with _trava_locks:
        lock = _locks_ws.get(ws)
        if lock is None:
            lock = threading.Lock()
            _locks_ws[ws] = lock
        return lock


def conciliar(ws: str) -> dict:
    """Refaz o cruzamento de todas as notas do cliente. Decisões humanas já tomadas são mantidas.
    Uma conferência por vez por workspace: evita corrida entre o trabalhador e o revisor."""
    with _lock_ws(ws):
        resultado, novas = db.transacao(lambda _conn: _conciliar_tx(ws))
    notificacoes.nota_com_problema(ws, novas)
    return resultado


def _conciliar(ws: str) -> dict:
    resultado, novas = db.transacao(lambda _conn: _conciliar_tx(ws))
    notificacoes.nota_com_problema(ws, novas)
    return resultado


def _conciliar_tx(ws: str) -> tuple[dict, list[dict]]:
    if db.POSTGRES:
        db.q("SELECT pg_advisory_xact_lock(hashtext(?))", (f"conciliar:{ws}",))
    contratos = db.q("SELECT * FROM contratos WHERE ws=?", (ws,))
    aditivos = db.q("SELECT * FROM aditivos WHERE ws=?", (ws,))
    notas = db.q("SELECT * FROM notas WHERE ws=? ORDER BY id", (ws,))
    tol = float(db.get_config(ws).get("tolerancia", "0") or 0)
    # Um documento ainda em "Dúvidas da leitura" que cita o CNPJ do prestador pode ser o contrato que falta:
    # nesse caso a nota espera a confirmação em vez de acusar "sem contrato".
    texto_duvida = ""
    for d in db.q("SELECT envio_id, pag_ini, pag_fim FROM docs WHERE ws=? AND status='revisao'", (ws,)):
        for p in originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"]):
            texto_duvida += " " + fiscal.so_digitos(p["texto"])
    abertas = 0
    novas = []  # divergências que apareceram agora: viram aviso fora do sistema (app/notificacoes.py)
    for nota in notas:
        achados, c, obs = avaliar_nota(nota, contratos, aditivos, notas, tol)
        esperando = False
        if (any(a[0] == "SEM_CONTRATO" for a in achados) and nota["cnpj_prestador"]
                and nota["cnpj_prestador"] in texto_duvida):
            achados = [a for a in achados if a[0] != "SEM_CONTRATO"]
            esperando = True
            obs = "Contrato ainda não confirmado: há um documento deste fornecedor na Revisão humana. A nota é conferida depois da confirmação."
        existentes = {}
        # Decididas primeiro: se a mesma regra ficou gravada duas vezes (conferências simultâneas em versões
        # antigas), vale a que já tem decisão humana e a cópia aberta sai.
        for d in db.q("SELECT * FROM divergencias WHERE nota_id=? ORDER BY status='aberta', id", (nota["id"],)):
            if d["regra"] not in existentes:
                existentes[d["regra"]] = d
            elif d["status"] == "aberta":
                db.x("DELETE FROM divergencias WHERE id=?", (d["id"],))
        vistas = set()
        for regra, msg, esperado, encontrado in achados:
            vistas.add(regra)
            sev = REGRAS[regra][1]
            if regra in existentes:
                db.x("UPDATE divergencias SET mensagem=?, esperado=?, encontrado=?, contrato_id=? WHERE id=?",
                     (msg, esperado, encontrado, c["id"] if c else None, existentes[regra]["id"]))
            else:
                db.x("""INSERT INTO divergencias(ws, nota_id, contrato_id, fornecedor_id, regra, severidade, mensagem,
                        esperado, encontrado, status, criado_em) VALUES(?,?,?,?,?,?,?,?,?, 'aberta', ?)""",
                     (ws, nota["id"], c["id"] if c else None, nota["fornecedor_id"], regra, sev, msg, esperado,
                      encontrado, db.agora()))
                novas.append({"numero": nota["numero"], "prestador": nota["nome_prestador"], "titulo": REGRAS[regra][0],
                              "mensagem": msg, "severidade": sev})
        for regra, d in existentes.items():
            if regra not in vistas and d["status"] == "aberta":
                db.x("DELETE FROM divergencias WHERE id=?", (d["id"],))
        sts = [d["status"] for d in db.q("SELECT status FROM divergencias WHERE nota_id=?", (nota["id"],))]
        if "aberta" in sts:
            status = "divergente"
            abertas += 1
        elif "rejeitada" in sts:
            status = "rejeitada"
        elif "aprovada" in sts:
            status = "aprovada"
        elif esperando:
            status = "pendente"
        else:
            status = "conciliada"
        db.x("UPDATE notas SET contrato_id=?, status=?, observacao=? WHERE id=?",
             (c["id"] if c else None, status, obs, nota["id"]))
    return {"notas": len(notas), "com_divergencia": abertas}, novas


# ------------------------------------------------------------------ decisão humana
def decidir(div_id: int, acao: str, comentario: str, usuario: str) -> dict:
    d = db.q("SELECT * FROM divergencias WHERE id=?", (div_id,), um=True)
    if not d:
        raise ResourceNotFoundError("Divergência não encontrada")
    status = resolver_status_divergencia(acao).value
    if status == "aberta":
        db.x("UPDATE divergencias SET status='aberta', decidido_por=NULL, decidido_em=NULL, comentario=NULL WHERE id=?", (div_id,))
    else:
        db.x("UPDATE divergencias SET status=?, decidido_por=?, decidido_em=?, comentario=? WHERE id=?",
             (status, usuario, db.agora(), comentario or None, div_id))
    nota = db.q("SELECT numero, nome_prestador FROM notas WHERE id=?", (d["nota_id"],), um=True)
    verbo = {"aprovada": "aprovou", "rejeitada": "rejeitou", "aberta": "reabriu"}[status]
    db.trilha(d["ws"], usuario, f"{verbo} “{REGRAS[d['regra']][0]}” da nota {nota['numero'] if nota else '?'}"
              + (f": {comentario}" if comentario else ""))
    conciliar(d["ws"])
    return {"ok": True, "status": status}


# ------------------------------------------------------------- acerto com gabarito
def medir(ws: str, gabarito: dict) -> dict:
    """Compara as divergências encontradas com as esperadas no gabarito do gerador sintético."""
    notas = db.q("SELECT * FROM notas WHERE ws=?", (ws,))
    idx = {(n["cnpj_prestador"], n["numero"], n["data_emissao"]): n for n in notas}
    vp = fp = fn = vn = regra_ok = encontradas = 0
    erros = []
    for inv in gabarito["invoices"]:
        n = idx.get((fiscal.so_digitos(inv["prestador_cnpj"]), str(inv["numero"]), inv["data_emissao"]))
        esperadas = {MAPA_REGRAS_GABARITO[r] for r in inv.get("scenario_reasons", []) if r in MAPA_REGRAS_GABARITO}
        if not n:
            fn += bool(esperadas)
            erros.append({"nota": inv["invoice_id"], "esperado": ", ".join(sorted(esperadas)) or "sem divergência",
                          "encontrado": "nota não foi lida"})
            continue
        encontradas += 1
        achadas = {d["regra"] for d in db.q("SELECT regra FROM divergencias WHERE nota_id=?", (n["id"],))}
        if esperadas and achadas:
            vp += 1
            regra_ok += esperadas <= achadas
        elif esperadas:
            fn += 1
        elif achadas:
            fp += 1
        else:
            vn += 1
        if esperadas != achadas:
            erros.append({"nota": inv["invoice_id"], "esperado": ", ".join(sorted(esperadas)) or "sem divergência",
                          "encontrado": ", ".join(sorted(achadas)) or "sem divergência"})
    pct = lambda a, b: round(100 * a / b, 1) if b else 0.0
    total = len(gabarito["invoices"])
    return {"notas_gabarito": total, "notas_lidas": encontradas, "pct_lidas": pct(encontradas, total),
            "divergencias_esperadas": vp + fn, "detectadas": vp, "falsos_alarmes": fp,
            "precisao": pct(vp, vp + fp), "cobertura": pct(vp, vp + fn), "regra_certa": pct(regra_ok, vp),
            "corretas_sem_alerta": vn, "erros": erros[:20], "total_erros": len(erros)}
