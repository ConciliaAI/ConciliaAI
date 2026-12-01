"""Encontra e esconde dados sensíveis no texto e na imagem das páginas."""
import re

from PIL import Image, ImageDraw

PADROES = {
    "cpf": [r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", r"\b\d{11}\b",
            r"(?i)\b(?:RG|R\.G\.)\s*(?:n[ºo°.]*)?\s*:?\s*[\dXx][\dXx.\-]{4,13}"],
    "banco": [r"(?i)\bAg(?:[êe]ncia|\.)\s*:?\s*\d{3,5}(?:-\d)?\s*[,;/]?\s*(?:Conta(?:\s+corrente)?|C/C|CC)\s*:?\s*[\d.\-]{4,15}"],
    "saude": [r"(?i)\bCID[\s\-:]*[A-Z]\d{2}(?:\.\d)?\b", r"(?i)\bdiagn[oó]stico\s*:\s*[^\n]{3,80}"],
    "endereco": [r"(?i)\b(?:Rua|Avenida|Av\.|Travessa|Alameda)\s+[^\n,]{3,60},?\s*(?:n[ºo°.]*\s*)?\d+"],
    "contato": [r"\(?\b\d{2}\)?\s?9?\d{4}-\d{4}\b", r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"],
}
ROTULO = {"cpf": "CPF/RG protegido", "banco": "conta protegida", "saude": "dado de saúde protegido",
          "endereco": "endereço protegido", "contato": "contato protegido",
          "nome": "nome protegido", "nascimento": "data de nascimento protegida"}
# Cópia protegida (o que todos veem): todas as categorias, sempre. "nome" e "nascimento" vêm das regras mais
# amplas de protecao_ia, as mesmas usadas antes da IA.
TODAS = [*PADROES, "nome", "nascimento"]
_DA_PROTECAO = {"CPF": "cpf", "DOC": "cpf", "BANCO": "banco", "CONTATO": "contato", "ENDERECO": "endereco",
                "SAUDE": "saude", "SENSIVEL": "saude", "NASCIMENTO": "nascimento", "PESSOA": "nome"}
_RE_ETIQUETA = re.compile(r"⟦[^⟧]*⟧")


def etiqueta(categoria: str) -> str:
    return f"⟦{ROTULO[categoria]}⟧"


def ativos(cfg: dict) -> list[str]:
    return [k for k in PADROES if cfg.get(k) == "1"]


def achar(texto: str, cats: list[str], extras: list[dict] | None = None):
    """Devolve lista de (inicio, fim, categoria) sem sobreposição."""
    achados = []
    for c in cats:
        for p in PADROES.get(c, ()):
            for m in re.finditer(p, texto or ""):
                achados.append((m.start(), m.end(), c))
    if "nome" in cats:
        from . import protecao_ia
        achados += [(ini, fim, _DA_PROTECAO[c]) for _, ini, fim, c in protecao_ia.achar(texto or "")]
    for e in extras or []:
        c, trecho = e.get("categoria"), (e.get("trecho") or "").strip()
        if c in cats and len(trecho) >= 4:
            i = (texto or "").find(trecho)
            while i >= 0:
                achados.append((i, i + len(trecho), c))
                i = texto.find(trecho, i + 1)
    # O que já virou etiqueta não é mascarado de novo (mascarar duas vezes dá o mesmo resultado).
    achados = [a for a in achados if re.search(r"[^\W_]", _RE_ETIQUETA.sub("", texto[a[0]:a[1]]))]
    achados.sort()
    limpo = []
    for a in achados:
        if limpo and a[0] < limpo[-1][1]:
            if a[1] > limpo[-1][1]:
                limpo[-1] = (limpo[-1][0], a[1], limpo[-1][2])
            continue
        limpo.append(a)
    return limpo


def mascarar_texto(texto: str, cats: list[str], extras=None, html=False) -> str:
    if not texto:
        return ""
    out, pos = [], 0
    for i, f, c in achar(texto, cats, extras):
        out.append(texto[pos:i])
        out.append(etiqueta(c))
        pos = f
    out.append(texto[pos:])
    return "".join(out)


def _por_linha(linhas: list[dict], cats, extras) -> list[list[tuple[int, int, str]]]:
    """Achados de cada linha, procurados no texto inteiro: pega o valor que está na linha de baixo do rótulo."""
    faixas, junto = [], ""
    for ln in linhas:
        t = ln.get("text") or ""
        faixas.append((len(junto), len(junto) + len(t)))
        junto += t + "\n"
    achados = achar(junto, cats, extras)
    return [[(max(i, a) - a, min(f, b) - a, c) for i, f, c in achados if i < b and a < f] for a, b in faixas]


def mascarar_linhas(linhas: list[dict], cats: list[str], extras=None) -> list[str]:
    """O texto de cada linha já mascarado (camada de texto do PDF)."""
    saida = []
    for ln, achados in zip(linhas, _por_linha(linhas, cats, extras)):
        t, partes, pos = ln.get("text") or "", [], 0
        for i, f, c in achados:
            partes += [t[pos:i], etiqueta(c)]
            pos = f
        saida.append("".join(partes) + t[pos:])
    return saida


def mascarar_imagem(png, linhas: list[dict], cats: list[str], extras=None) -> Image.Image:
    """png: caminho ou arquivo em memória (BytesIO)."""
    im = Image.open(png).convert("RGB")
    if not cats:
        return im
    d = ImageDraw.Draw(im)
    linhas = [ln for ln in linhas or [] if ln.get("text")]
    for ln, achados in zip(linhas, _por_linha(linhas, cats, extras)):
        x0, y0, x1, y1 = ln["box"]
        letra = (x1 - x0) / len(ln["text"])
        # A posição de cada letra é uma estimativa: a tarja sobra uma letra e meia de cada lado.
        for i, f, _ in achados:
            d.rectangle([x0 + letra * (i - 1.5) - 3, y0 - 2, x0 + letra * (f + 1.5) + 3, y1 + 2], fill=(15, 30, 61))
    return im
