"""Leitura e conferência interna do DANFE (NF-e de produto) que chega em PDF ou imagem.

O DANFE não tem contrato para cruzar: a conferência é da nota com ela mesma. As contas que fecham numa nota
verdadeira (itens, totais, parcelas, ICMS, dígitos do CNPJ e da chave, datas) são refeitas e cada diferença
vira um problema com o valor esperado e o encontrado. Regras são código, não opinião da IA.

A leitura usa a posição das linhas na página (rótulo em cima, valor embaixo, na mesma célula), que é como
todo DANFE é impresso. Serve para a camada de texto do PDF e para o OCR de página digitalizada.
"""
import hashlib
import json
import re
from statistics import median

from . import db, fiscal, originais
from .analise import norm

TIPO_NFE = "Nota fiscal de produto (NF-e)"

REGRAS = {
    "CNPJ_INVALIDO": ("CNPJ do emitente inválido", "critica"),
    "CHAVE_INVALIDA": ("Chave de acesso inválida", "alta"),
    "CHAVE_DIVERGENTE": ("Chave de acesso não corresponde à nota", "alta"),
    "TOTAL_NOTA": ("Total da nota não fecha", "alta"),
    "SOMA_ITENS": ("Soma dos itens diferente do total dos produtos", "alta"),
    "ITEM_CALCULO": ("Item com quantidade × preço errado", "alta"),
    "FATURAS": ("Parcelas não somam o total da nota", "media"),
    "ICMS": ("ICMS não confere", "media"),
    "DATAS": ("Datas inconsistentes", "media"),
    "NOTA_DUPLICADA": ("Nota enviada mais de uma vez", "alta"),
    "LEITURA_INCOMPLETA": ("Conferência incompleta", "baixa"),
}

# Rótulos das células (sem acento, minúsculos). O mais comprido ganha: "valor do icms subst" antes de "valor do icms".
ROTULOS = {
    "emissao": ["data da emissao", "data de emissao", "data emissao"],
    "saida": ["data da saida/entrada", "data da saida / entrada", "data de saida/entrada", "data da saida",
              "data de saida", "data saida"],
    "bc_icms": ["base de calc. do icms", "base de calculo do icms", "base de calc do icms", "bc do icms"],
    "icms": ["valor do icms", "v. icms", "vl. icms"],
    "bc_icms_st": ["base de calc. icms s.t.", "base de calc. do icms subst.", "base de calculo do icms subst.",
                   "base de calculo do icms st", "base de calc. icms st"],
    "icms_st": ["valor do icms subst.", "valor do icms subst", "valor do icms st", "valor do icms substituicao", "v. icms subst."],
    "v_prod": ["v. total produtos", "valor total dos produtos", "v. total dos produtos", "valor total produtos",
               "vl. total dos produtos"],
    "frete": ["valor do frete", "v. frete"],
    "seguro": ["valor do seguro", "v. seguro"],
    "desconto": ["desconto", "valor do desconto", "v. desconto"],
    "outras": ["outras despesas acessorias", "outras despesas acess.", "outras despesas"],
    "outras_ipi": ["outras despesas / v. ipi", "outras desp. / v. ipi"],
    "ipi": ["valor do ipi", "valor total do ipi", "v. ipi", "v. total ipi"],
    "v_nota": ["v. total da nota", "valor total da nota", "vl. total da nota", "valor total nota"],
    "cnpj": ["cnpj", "cnpj / cpf", "cnpj/cpf"],
    "nome": ["nome / razao social", "nome/razao social", "razao social", "nome"],
}
_TODOS = sorted(((r, campo) for campo, rs in ROTULOS.items() for r in rs), key=lambda x: -len(x[0]))

RE_DINHEIRO = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2,4}|-?\d+,\d{2,4}")
RE_CHAVE = re.compile(r"(?<!\d)(\d{4}(?:[ .]?\d{4}){10})(?!\d)")
RE_NUMERO = re.compile(r"(?i)\bN[º°o]\.?\s*:?\s*(\d{1,3}(?:\.\d{3}){0,3}|\d{1,9})\b")
RE_SERIE = re.compile(r"(?i)\bS[EÉ]RIE\s*:?\s*(\d{1,3})\b")
RE_RECEBEMOS = re.compile(r"(?i)RECEBEMOS DE (.+?) OS PRODUTOS")


# ------------------------------------------------------------------ utilidades
def dv_chave(c43: str) -> str:
    soma, p = 0, 2
    for ch in reversed(c43):
        soma += int(ch) * p
        p = 2 if p == 9 else p + 1
    r = soma % 11
    return "0" if r < 2 else str(11 - r)


def _num(s) -> float | None:
    m = RE_DINHEIRO.search(str(s or ""))
    if m:
        return round(float(m.group(0).replace(".", "").replace(",", ".")), 4)
    t = re.sub(r"[^\d]", "", str(s or ""))
    return float(t) if t and re.fullmatch(r"\s*\d+\s*", str(s)) else None


def _brl(v) -> str:
    return fiscal.brl(v)


def _perto(a, b, tol=0.02) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol


class _L:
    __slots__ = ("t", "n", "x0", "y0", "x1", "y1")

    def __init__(self, t, box, dy=0):
        self.t = t.strip()
        self.n = norm(self.t).strip()
        self.x0, self.y0, self.x1, self.y1 = box[0], box[1] + dy, box[2], box[3] + dy

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


def _rotulo(ln: _L):
    """(campo, resto) se a linha é um rótulo conhecido; resto = o que vier colado depois (OCR junta)."""
    for r, campo in _TODOS:
        if ln.n == r:
            return campo, ""
        if ln.n.startswith(r + " ") or ln.n.startswith(r + ":"):
            resto = ln.t[len(r):].strip(" :")
            if re.search(r"\d", resto) or campo in ("nome",):
                return campo, resto
    return None


# ------------------------------------------------------------------ leitura
def _paginas_linhas(paginas: list[dict]) -> list[list[_L]]:
    out = []
    for p in paginas:
        linhas = p.get("linhas")
        if isinstance(linhas, str):
            try:
                linhas = json.loads(linhas)
            except ValueError:
                linhas = []
        ls = [_L(l["text"], l["box"]) for l in (linhas or []) if l.get("text", "").strip()]
        if ls:
            hm = median(l.h for l in ls)
            ls = [l for l in ls if l.h <= hm * 3]  # marca d'água e carimbos gigantes atrapalham a geometria
        out.append(ls)
    return out


def _valor_da_celula(rot: _L, linhas: list[_L], rotulos_ids: set) -> _L | None:
    # A célula vai do rótulo até o próximo rótulo à direita na mesma altura.
    direita = [l.x0 for l in linhas if id(l) in rotulos_ids and l is not rot and abs(l.cy - rot.cy) < rot.h * 0.7
               and l.x0 > rot.x0 + 2]
    limite = min(direita) if direita else 10 ** 9
    cands = [l for l in linhas if id(l) not in rotulos_ids and l.cy > rot.cy + rot.h * 0.3
             and l.y0 < rot.y1 + max(rot.h, 12) * 2.2 and l.cx >= rot.x0 - 4 and l.cx < limite]
    return min(cands, key=lambda l: (l.y0 - rot.y1, l.x0)) if cands else None


def _titulo(linhas, *nomes):
    for l in linhas:
        if any(l.n.startswith(n) for n in nomes):
            return l
    return None


def _ler_pagina(linhas: list[_L]) -> dict:
    texto = "\n".join(l.t for l in linhas)
    rotulados = {}
    for l in linhas:
        r = _rotulo(l)
        if r:
            rotulados[id(l)] = (l, *r)
    ids = set(rotulados)
    titulo_dest = _titulo(linhas, "destinatario", "destinatario/remetente")
    titulo_itens = _titulo(linhas, "dados dos produtos", "itens da nota", "dados do produto")
    campos, cnpjs = {}, []
    for l, campo, resto in sorted(rotulados.values(), key=lambda x: (x[0].y0, x[0].x0)):
        v = resto or (lambda c: c.t if c else None)(_valor_da_celula(l, linhas, ids))
        if not v:
            continue
        if campo == "cnpj":
            cnpjs.append((l, v))
        elif campo == "nome":
            if titulo_dest and l.y0 > titulo_dest.y0 and "destinatario" not in campos:
                campos["destinatario"] = v
        elif campo == "outras_ipi":
            partes = [_num(x) for x in v.split("/")]
            if len(partes) == 2:
                campos.setdefault("outras", partes[0])
                campos.setdefault("ipi", partes[1])
        elif campo in ("emissao", "saida"):
            campos.setdefault(campo, fiscal.data(v))
        elif campo not in campos:
            campos[campo] = _num(v)
    # CNPJ do emitente: o primeiro acima do quadro do destinatário; o do destinatário, o primeiro dentro dele.
    corte = titulo_dest.y0 if titulo_dest else None
    for l, v in cnpjs:
        d = fiscal.so_digitos(v)
        if len(d) != 14:
            continue
        if corte is None or l.y0 < corte:
            campos.setdefault("cnpj_emitente", d)
        elif not titulo_itens or l.y0 < titulo_itens.y0:
            campos.setdefault("cnpj_destinatario", d)
    if "cnpj_emitente" not in campos:
        antes = texto.split("DESTINAT")[0] if "DESTINAT" in texto.upper() else texto
        m = fiscal.RE_CNPJ.search(antes)
        if m:
            campos["cnpj_emitente"] = fiscal.so_digitos(m.group(0))
    m = RE_CHAVE.search(texto)
    if m:
        campos["chave"] = re.sub(r"\D", "", m.group(1))
    m = RE_NUMERO.search(texto)
    if m:
        campos["numero"] = str(int(re.sub(r"\D", "", m.group(1))))
    m = RE_SERIE.search(texto)
    if m:
        campos["serie"] = str(int(m.group(1)))
    m = RE_RECEBEMOS.search(re.sub(r"\s+", " ", texto))
    if m:
        campos["emitente"] = m.group(1).strip()
    campos["parcelas"] = _ler_faturas(linhas)
    campos["itens"] = _ler_itens(linhas, titulo_itens)
    return campos


def _ler_faturas(linhas):
    ini = _titulo(linhas, "fatura", "faturas", "duplicatas")
    if not ini:
        return []
    fim = _titulo([l for l in linhas if l.y0 > ini.y1], "calculo do imposto", "calculo do icms")
    bloco = [l for l in linhas if l.y0 > ini.y0 and (not fim or l.y1 <= fim.y0)]
    valores = [l for l in bloco if RE_DINHEIRO.fullmatch(re.sub(r"^R\$\s*", "", l.t).strip())]
    datas_ = [l for l in bloco if fiscal.RE_DATA_BR.fullmatch(l.t.strip())]
    parcelas = []
    for v in sorted(valores, key=lambda l: (round(l.cy / max(l.h, 1)), l.x0)):
        # Vencimento da parcela: a data mais perto (mesma coluna, logo acima ou ao lado).
        perto = min(datas_, key=lambda d: abs(d.cx - v.cx) + abs(d.cy - v.cy) * 2, default=None)
        parcelas.append({"valor": _num(v.t), "vencimento": fiscal.data(perto.t) if perto else None})
    return parcelas


COLUNAS = {
    "codigo": ["codigo", "cod. prod", "cod."],
    "descricao": ["descricao"],
    "ncm": ["ncm/sh", "ncm"],
    "cfop": ["cfop"],
    "un": ["un", "unid", "unid."],
    "qtd": ["quant.", "quant", "qtde", "qtd", "qtd.", "quantidade"],
    "v_unit": ["v. unit.", "v. unit", "preco un", "valor unit.", "valor unitario", "vl. unit.", "v.unit", "preco unit."],
    "v_total": ["v. total", "preco total", "valor total", "vl. total", "v.total"],
    "bc_icms": ["bc icms", "b.calc icms", "base icms", "bc. icms"],
    "v_icms": ["v. icms", "vr.icms", "valor icms", "vl. icms", "v.icms", "vr. icms"],
    "v_ipi": ["v. ipi", "vr.ipi", "valor ipi", "vl. ipi", "v.ipi", "vr. ipi"],
    "aliq_icms": ["aliq. icms", "% icms", "aliq icms", "aliq.icms"],
    "aliq_ipi": ["aliq. ipi", "% ipi", "aliq ipi", "aliq.ipi"],
}


def _ler_itens(linhas, titulo):
    if not titulo:
        return []
    abaixo = [l for l in linhas if l.y0 > titulo.y1 - 1]
    # Cabeçalho: a primeira faixa logo abaixo do título que tem "descri".
    cab_desc = next((l for l in sorted(abaixo, key=lambda l: l.y0) if l.n.startswith("descri")), None)
    if not cab_desc:
        return []
    faixa = [l for l in abaixo if abs(l.cy - cab_desc.cy) < cab_desc.h * 0.8]
    colunas = []
    for l in faixa:
        for col, nomes in COLUNAS.items():
            if any(l.n == n or l.n.startswith(n + " ") for n in nomes) and col not in [c for c, _ in colunas]:
                colunas.append((col, l))
                break
    if not any(c == "v_total" for c, _ in colunas):
        return []
    colunas.sort(key=lambda c: c[1].cx)
    limites = [(colunas[i][1].cx + colunas[i + 1][1].cx) / 2 for i in range(len(colunas) - 1)]
    fim = _titulo([l for l in linhas if l.y0 > cab_desc.y1], "calculo do issqn", "dados adicionais", "informacoes complementares")
    corpo = [l for l in linhas if l.y0 > cab_desc.y1 - 1 and l not in faixa and (not fim or l.y1 <= fim.y0)]
    corpo.sort(key=lambda l: l.cy)
    linhas_tab, atual = [], []
    for l in corpo:
        if atual and abs(l.cy - median(x.cy for x in atual)) > l.h * 0.6:
            linhas_tab.append(atual)
            atual = []
        atual.append(l)
    if atual:
        linhas_tab.append(atual)
    itens = []
    for faixa_item in linhas_tab:
        item = {}
        for l in sorted(faixa_item, key=lambda l: l.x0):
            # Descrição começa à esquerda do centro do cabeçalho: usa o início do texto para achar a coluna.
            ref = l.x0 + 6 if not RE_DINHEIRO.fullmatch(l.t) else l.cx
            i = sum(1 for lim in limites if ref > lim)
            col = colunas[i][0]
            item[col] = f"{item[col]} {l.t}" if col in item else l.t
        if not any(RE_DINHEIRO.search(item.get(k, "")) for k in ("v_total", "v_unit")):
            if itens and item.get("descricao"):
                itens[-1]["descricao"] += " " + item["descricao"]  # descrição quebrada em duas linhas
            continue
        itens.append({
            "codigo": item.get("codigo"), "descricao": item.get("descricao", ""), "ncm": item.get("ncm"),
            "cfop": item.get("cfop"), "un": item.get("un"), "qtd": _num(item.get("qtd")),
            "v_unit": _num(item.get("v_unit")), "v_total": _num(item.get("v_total")),
            "bc_icms": _num(item.get("bc_icms")), "v_icms": _num(item.get("v_icms")),
            "v_ipi": _num(item.get("v_ipi")), "aliq_icms": _num(item.get("aliq_icms")), "aliq_ipi": _num(item.get("aliq_ipi")),
        })
    return itens


def ler(paginas: list[dict]) -> list[dict]:
    """Páginas (com 'linhas' e 'n') -> uma nota por chave de acesso. Página sem chave continua a nota anterior."""
    notas = []
    for p, linhas in zip(paginas, _paginas_linhas(paginas)):
        if not linhas:
            continue
        c = _ler_pagina(linhas)
        if notas and (not c.get("chave") or c.get("chave") == notas[-1].get("chave")) and not c.get("v_nota"):
            notas[-1]["itens"] += c["itens"]
            notas[-1]["paginas"].append(p.get("n"))
            continue
        c["paginas"] = [p.get("n")]
        notas.append(c)
    return notas


# ------------------------------------------------------------------ conferência
def conferir(n: dict) -> list[dict]:
    achados = []

    def add(regra, msg, esperado="", encontrado=""):
        titulo, sev = REGRAS[regra]
        achados.append({"regra": regra, "titulo": titulo, "severidade": sev, "mensagem": msg,
                        "esperado": esperado, "encontrado": encontrado})

    faltando = [nome for campo, nome in (("v_nota", "valor total da nota"), ("v_prod", "total dos produtos"),
                                         ("cnpj_emitente", "CNPJ do emitente"), ("chave", "chave de acesso"))
                if n.get(campo) in (None, "")]
    if not n.get("itens"):
        faltando.append("itens")
    if faltando:
        add("LEITURA_INCOMPLETA", f"Não foi possível ler: {', '.join(faltando)}. As contas que dependem disso não foram feitas.",
            "Campos legíveis", "Faltando: " + ", ".join(faltando))

    cnpj = n.get("cnpj_emitente")
    if cnpj and not fiscal.cnpj_valido(cnpj):
        add("CNPJ_INVALIDO", f"O CNPJ do emitente {fiscal.fmt_cnpj(cnpj)} tem dígito verificador errado: não existe.",
            "CNPJ com dígitos verificadores válidos", fiscal.fmt_cnpj(cnpj))

    chave = n.get("chave")
    if chave:
        if len(chave) != 44:
            add("CHAVE_INVALIDA", f"A chave de acesso tem {len(chave)} dígitos; deveria ter 44.", "44 dígitos", chave)
        elif dv_chave(chave[:43]) != chave[43]:
            add("CHAVE_INVALIDA", "O último dígito da chave de acesso (verificador) não confere com os 43 anteriores.",
                f"Dígito {dv_chave(chave[:43])}", f"Dígito {chave[43]}")
        else:
            if cnpj and chave[6:20] != cnpj:
                add("CHAVE_DIVERGENTE", "O CNPJ dentro da chave de acesso é diferente do CNPJ do emitente impresso na nota.",
                    fiscal.fmt_cnpj(cnpj), fiscal.fmt_cnpj(chave[6:20]))
            if n.get("numero") and int(chave[25:34]) != int(n["numero"]):
                add("CHAVE_DIVERGENTE", "O número dentro da chave de acesso é diferente do número da nota.",
                    n["numero"], str(int(chave[25:34])))

    itens = n.get("itens") or []
    for k, it in enumerate(itens, 1):
        q, p, t = it.get("qtd"), it.get("v_unit"), it.get("v_total")
        if q is not None and p is not None and t is not None:
            calc = round(q * p, 2)
            # Preço unitário impresso com 2 casas pode arredondar: tolera meio centavo por unidade.
            if abs(calc - t) > max(0.02, q * 0.005 + 0.01):
                add("ITEM_CALCULO", f"Item {k} ({(it.get('descricao') or '').strip()[:60]}): {q:g} × {_brl(p)} = {_brl(calc)}, "
                                    f"mas a nota mostra {_brl(t)}. Diferença de {_brl(t - calc)}.", _brl(calc), _brl(t))

    soma = round(sum(it["v_total"] for it in itens if it.get("v_total") is not None), 2)
    vp = n.get("v_prod")
    if itens and vp is not None and not _perto(soma, vp):
        add("SOMA_ITENS", f"Os itens somam {_brl(soma)}, mas o total dos produtos impresso é {_brl(vp)}. Diferença de {_brl(soma - vp)}.",
            _brl(soma), _brl(vp))

    vn = n.get("v_nota")
    if vn is not None and vp is not None:
        g = lambda c: n.get(c) or 0.0
        calc = round(vp + g("frete") + g("seguro") + g("outras") + g("ipi") + g("icms_st") - g("desconto"), 2)
        if not _perto(calc, vn):
            partes = [f"produtos {_brl(vp)}"] + [f"{nome} {_brl(g(c))}" for c, nome in
                                                 (("frete", "frete"), ("seguro", "seguro"), ("outras", "outras despesas"),
                                                  ("ipi", "IPI"), ("icms_st", "ICMS ST")) if g(c)]
            if g("desconto"):
                partes.append(f"menos desconto {_brl(g('desconto'))}")
            add("TOTAL_NOTA", f"O total da nota deveria ser {_brl(calc)} ({', '.join(partes)}), mas está {_brl(vn)}. "
                              f"Diferença de {_brl(vn - calc)}.", _brl(calc), _brl(vn))

    parcelas = n.get("parcelas") or []
    if parcelas and vn is not None:
        sp = round(sum(p["valor"] for p in parcelas if p.get("valor") is not None), 2)
        if not _perto(sp, vn):
            add("FATURAS", f"As {len(parcelas)} parcela(s) somam {_brl(sp)}, mas o total da nota é {_brl(vn)}. Diferença de {_brl(sp - vn)}.",
                _brl(vn), _brl(sp))

    icms_itens = [it["v_icms"] for it in itens if it.get("v_icms") is not None]
    if icms_itens and n.get("icms") is not None:
        s = round(sum(icms_itens), 2)
        if not _perto(s, n["icms"], 0.05):
            add("ICMS", f"O ICMS dos itens soma {_brl(s)}, mas o valor do ICMS no cálculo do imposto é {_brl(n['icms'])}.",
                _brl(s), _brl(n["icms"]))
    for k, it in enumerate(itens, 1):
        bc, al, vi = it.get("bc_icms"), it.get("aliq_icms"), it.get("v_icms")
        if bc and al is not None and vi is not None and not _perto(round(bc * al / 100, 2), vi, 0.05):
            add("ICMS", f"Item {k}: base {_brl(bc)} × {al:g}% = {_brl(round(bc * al / 100, 2))}, mas o ICMS do item é {_brl(vi)}.",
                _brl(round(bc * al / 100, 2)), _brl(vi))
            break
    if n.get("bc_icms") is not None and itens and all(it.get("bc_icms") is not None for it in itens):
        sb = round(sum(it["bc_icms"] for it in itens), 2)
        if not _perto(sb, n["bc_icms"], 0.05) and not any(a["regra"] == "ICMS" for a in achados):
            add("ICMS", f"A base de cálculo dos itens soma {_brl(sb)}, mas a base do ICMS da nota é {_brl(n['bc_icms'])}.",
                _brl(sb), _brl(n["bc_icms"]))

    em, sa = n.get("emissao"), n.get("saida")
    fd = fiscal.fmt_data
    if em and sa and sa < em:
        add("DATAS", f"A data de saída ({fd(sa)}) é anterior à data de emissão ({fd(em)}).", f"A partir de {fd(em)}", fd(sa))
    elif em:
        cedo = [p["vencimento"] for p in parcelas if p.get("vencimento") and p["vencimento"] < em]
        if cedo:
            add("DATAS", f"Parcela vencendo em {fd(cedo[0])}, antes da emissão da nota ({fd(em)}).", f"A partir de {fd(em)}", fd(cedo[0]))

    # Uma regra aparece uma vez por nota (a primeira ocorrência explica; as demais repetem).
    vistas, unicos = set(), []
    for a in achados:
        chave_a = (a["regra"], a["mensagem"][:20] if a["regra"] == "CHAVE_DIVERGENTE" else "")
        if chave_a not in vistas:
            vistas.add(chave_a)
            unicos.append(a)
    return unicos


# ------------------------------------------------------------------ registro
def _dados_publicos(n: dict, problemas: list, doc_id: int) -> dict:
    """No mesmo formato dos XML fiscais (tela Documentos fiscais)."""
    chave = n.get("chave")
    status_chave = None
    if chave:
        status_chave = "valida" if len(chave) == 44 and dv_chave(chave[:43]) == chave[43] else "digito_verificador_invalido"
    return {
        "modelo": "55", "tipo": "nfe", "versao": None, "origem": "danfe_pdf", "doc_id": doc_id,
        "paginas": n.get("paginas"),
        "campos": {
            "numero": n.get("numero"), "serie": n.get("serie"), "emissao": n.get("emissao"),
            "saida_entrada": n.get("saida"), "valor_total": n.get("v_nota"), "chave_acesso": chave,
            "status_chave": status_chave,
            "emitente": {"nome": n.get("emitente"), "cnpj": fiscal.fmt_cnpj(n.get("cnpj_emitente")) if n.get("cnpj_emitente") else None},
            "destinatario": {"nome": n.get("destinatario"),
                             "cnpj": fiscal.fmt_cnpj(n.get("cnpj_destinatario")) if n.get("cnpj_destinatario") else None},
            "totais": {k: n.get(c) for k, c in (("base_calculo_icms", "bc_icms"), ("valor_icms", "icms"),
                                                 ("valor_icms_st", "icms_st"), ("valor_produtos", "v_prod"),
                                                 ("valor_frete", "frete"), ("valor_seguro", "seguro"),
                                                 ("desconto", "desconto"), ("outras_despesas", "outras"),
                                                 ("valor_ipi", "ipi"), ("valor_nota", "v_nota")) if n.get(c) is not None},
            "cobranca": [{"vencimento": fiscal.fmt_data(p.get("vencimento")) if p.get("vencimento") else None,
                          "valor": p.get("valor")} for p in n.get("parcelas") or []],
        },
        "itens": [{"codigo": it.get("codigo"), "descricao": it.get("descricao"), "ncm": it.get("ncm"),
                   "cfop": it.get("cfop"), "quantidade": it.get("qtd"), "valor_unitario": it.get("v_unit"),
                   "valor_produtos": it.get("v_total"), "valor_icms": it.get("v_icms")} for it in n.get("itens") or []],
        "conferencia": problemas,
        "avisos": [],
        "validacao": {"xsd": "não se aplica", "motivo_xsd": "Lido do DANFE em PDF/imagem, não de XML."},
        "protocolo": {},
        "proveniencia": {},
    }


def registrar_doc(did: int) -> dict:
    """Lê e confere as notas de um documento DANFE já separado e grava em documentos_fiscais.
    Devolve {"notas": n, "com_problema": k}."""
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    if not d or d["tipo"] != TIPO_NFE or d["status"] != "confirmado":
        return {"notas": 0, "com_problema": 0}
    pags = originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
    notas = ler(pags)
    nome_arq = db.q("SELECT nome FROM envios WHERE id=?", (d["envio_id"],), um=True)
    com_problema = 0
    ids = []
    for n in notas:
        problemas = conferir(n)
        if n.get("chave"):
            outra = db.q("""SELECT id, envio_id FROM documentos_fiscais WHERE ws=? AND chave=? AND sha256 NOT LIKE ?
                            ORDER BY id LIMIT 1""",
                         (d["ws"], n["chave"], f"danfe:{d['envio_id']}:{n['paginas'][0]}%"), um=True)
            if outra:
                titulo, sev = REGRAS["NOTA_DUPLICADA"]
                problemas.append({"regra": "NOTA_DUPLICADA", "titulo": titulo, "severidade": sev,
                                  "mensagem": f"A mesma chave de acesso já foi recebida no envio #{outra['envio_id']}.",
                                  "esperado": "Uma nota por chave de acesso", "encontrado": f"Repetida (envio #{outra['envio_id']})"})
        if any(p["regra"] != "LEITURA_INCOMPLETA" for p in problemas):
            com_problema += 1
        dados = _dados_publicos(n, problemas, did)
        visivel = originais.fiscal_visivel(dados)
        original = {"dados": json.dumps(dados, ensure_ascii=False)}
        campos = {"numero": n.get("numero"), "chave": n.get("chave"), "emissao": n.get("emissao"),
                  "emissor": originais.participante_visivel(visivel, "emitente", n.get("emitente")),
                  "destinatario": originais.participante_visivel(visivel, "destinatario", n.get("destinatario"))}
        protegido = {"dados": json.dumps(visivel, ensure_ascii=False)}
        sha = f"danfe:{d['envio_id']}:{n['paginas'][0]}:" + hashlib.sha256(json.dumps(n, sort_keys=True, default=str).encode()).hexdigest()[:16]
        prefixo = f"danfe:{d['envio_id']}:{n['paginas'][0]}:%"
        atual = db.q("SELECT id FROM documentos_fiscais WHERE ws=? AND sha256 LIKE ?", (d["ws"], prefixo), um=True)
        if atual:
            originais.atualizar("documentos_fiscais", atual["id"], original, {**campos, **protegido, "sha256": sha})
            ids.append(atual["id"])
        else:
            pagina = f"pág. {n['paginas'][0]}" + (f"–{n['paginas'][-1]}" if len(n["paginas"]) > 1 else "")
            ids.append(originais.inserir("documentos_fiscais", {
                **campos, "ws": d["ws"], "envio_id": d["envio_id"],
                "nome_arquivo": f"{nome_arq['nome'] if nome_arq else 'DANFE'} ({pagina})", "sha256": sha,
                "modelo": "55", "tipo": "nfe", "versao": "DANFE (PDF)", "criado_em": db.agora(),
            }, original, protegido))
    db.x("UPDATE docs SET dados=? WHERE id=?",
         (json.dumps({"danfe": ids, "motor": "local"}, ensure_ascii=False), did))
    return {"notas": len(notas), "com_problema": com_problema}


def _problemas_do_doc(did: int) -> list:
    """Problemas (exceto leitura incompleta) das notas gravadas a partir deste documento."""
    d = db.q("SELECT dados FROM docs WHERE id=?", (did,), um=True)
    try:
        ids = json.loads(d["dados"] or "{}").get("danfe") or []
    except (ValueError, TypeError, AttributeError):
        ids = []
    out = []
    for fid in ids:
        f = db.q("SELECT dados FROM documentos_fiscais WHERE id=?", (fid,), um=True)
        out += [p for p in problemas_de(f["dados"] if f else "") if p["regra"] != "LEITURA_INCOMPLETA"]
    return out


def registrar_envio(eid: int) -> dict:
    """Confere os DANFEs do envio. O que tiver conta que não fecha vai para a Revisão humana
    (duvida='conferencia'); quando a pessoa aceita, o documento volta confirmado e não é reenviado."""
    tot = {"notas": 0, "com_problema": 0}
    for d in db.q("SELECT id FROM docs WHERE envio_id=? AND tipo=? AND status='confirmado'", (eid, TIPO_NFE)):
        r = registrar_doc(d["id"])
        tot["notas"] += r["notas"]
        tot["com_problema"] += r["com_problema"]
        problemas = _problemas_do_doc(d["id"])
        if problemas:
            db.x("UPDATE docs SET status='revisao', duvida='conferencia', motivo=?, sinais=? WHERE id=?",
                 (f"{problemas[0]['titulo']}: {problemas[0]['mensagem']}",
                  json.dumps([f"{p['titulo']}: {p['mensagem']}" for p in problemas], ensure_ascii=False), d["id"]))
    return tot


def pendentes(ws: str) -> int:
    """DANFEs confirmados antes desta conferência existir: lê agora (envios antigos)."""
    n = 0
    for d in db.q("SELECT id FROM docs WHERE ws=? AND tipo=? AND status='confirmado' AND dados IS NULL", (ws, TIPO_NFE)):
        registrar_doc(d["id"])
        n += 1
    return n


def problemas_de(dados_json: str) -> list:
    try:
        return json.loads(dados_json).get("conferencia") or []
    except (ValueError, AttributeError):
        return []
