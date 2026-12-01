"""Regras puras de limpeza de OCR, extração básica, classificação de subtipos e integridade de documentos."""
from __future__ import annotations

import re

from .shared import normalizar_maiusculo, normalizar_texto

RE_CPF = re.compile(r"\b(\d{3}\.\d{3}\.\d{3}-\d{2})\b")
RE_PESSOA = re.compile(
    r"(?im)^\s*(?:nome(?: do colaborador| do empregado| do funcion[aá]rio)?|colaborador|empregado|"
    r"funcion[aá]rio|trabalhador|paciente|favorecido)\s*[:\-]\s*([A-ZÀ-Ü][A-Za-zÀ-ü.' ]{3,60})"
)
RE_EMPRESA_NOME = re.compile(r"(?i)\b(ME|LTDA|S\.?A\.?|EIRELI|EPP)\b")
RE_EMPRESA = re.compile(
    r"(?im)(?:empresa(?: contratada)?|empregador|raz[aã]o social|contratada)\s*[:\-]\s*([^\n]{3,70}?)(?:\s{2,}|\s+CNPJ|$)"
)
RE_PAG = re.compile(r"(?i)\b(?:p[aá]gina|p[aá]g\.?|folha|fls?\.?)\s*(\d{1,3})\s*(?:de|/)\s*(\d{1,3})\b")


def limpar_ocr(texto: str) -> str:
    """O OCR às vezes troca espaço por ponto ('Pedro.Henrique', 'ME.CNPJ')."""
    t = re.sub(r"(?<=[A-Za-zÀ-ü])[.\-](?=[A-Za-zÀ-ü]{2})", " ", texto or "")
    return re.sub(r"[ \t]*:[ \t.:;,]*", ": ", t)


def extrair_basico(texto: str) -> dict:
    """Extrai sinais básicos locais (CPF, nome, empresa e paginação 'k de n')."""
    texto = limpar_ocr(texto)
    cpf = RE_CPF.search(texto or "")
    pes = RE_PESSOA.search(texto or "")
    emp = RE_EMPRESA.search(texto or "")
    pag = RE_PAG.search(texto or "")
    return {
        "cpf": cpf.group(1) if cpf else None,
        "pessoa": " ".join(pes.group(1).split()).strip(" .") if pes else None,
        "empresa": " ".join(emp.group(1).split()).strip(" .:;,-") if emp else None,
        "pag": (int(pag.group(1)), int(pag.group(2))) if pag else None,
    }


def palavras_chave(texto: str) -> set[str]:
    """Vocabulário normalizado (>= 4 letras) presente no texto."""
    return {w for w in re.findall(r"[a-z]{4,}", normalizar_texto(texto))}


SINAIS = {
    "nfse": (
        (r"\bNFS[\s.-]?E\b", 5, "Sigla NFS-e"),
        (r"\bNOTA\s+FISCAL\s+DE\s+SERVICOS\b", 5, "Nota fiscal de serviços"),
        (r"\bDANFSE\b", 7, "Documento auxiliar da NFS-e"),
        (r"\bPRESTADOR\s+DE\s+SERVICOS\b", 1, "Prestador de serviços"),
    ),
    "danfe": (
        (r"\bDANFE\b", 7, "Documento auxiliar da NF-e"),
        (r"\bDOCUMENTO\s+AUXILIAR\s+DA\s+NOTA\s+FISCAL\s+ELETRONICA\b", 6, "Título de DANFE"),
        (r"\bCHAVE\s+DE\s+ACESSO\b", 1, "Chave de acesso"),
    ),
    "nfce": (
        (r"\bNFC[\s.-]?E\b", 7, "Sigla NFC-e"),
        (r"\bDANFCE\b", 7, "Documento auxiliar da NFC-e"),
        (r"\bNOTA\s+FISCAL\s+DE\s+CONSUMIDOR\s+ELETRONICA\b", 7, "Nota fiscal de consumidor eletrônica"),
    ),
    "cte": (
        (r"\bCT[\s.-]?E\b", 5, "Sigla CT-e"),
        (r"\bDACTE\b", 7, "Documento auxiliar do CT-e"),
        (r"\bCONHECIMENTO\s+DE\s+TRANSPORTE\s+ELETRONICO\b", 7, "Conhecimento de transporte eletrônico"),
    ),
    "aditivo": (
        (r"\bTERMO\s+ADITIVO\b", 7, "Termo aditivo"),
        (r"\bADITIVO\s+(?:AO|DO)\s+CONTRATO\b", 6, "Aditivo ao contrato"),
        (r"\bADITIVO\s+CONTRATUAL\b", 6, "Aditivo contratual"),
    ),
    "distrato": (
        (r"\bTERMO\s+DE\s+DISTRATO\b", 7, "Termo de distrato"),
        (r"\bDISTRATO\s+CONTRATUAL\b", 7, "Distrato contratual"),
    ),
    "boleto": (
        (r"\bBOLETO\s+BANCARIO\b", 7, "Boleto bancário"),
        (r"\bLINHA\s+DIGITAVEL\b", 5, "Linha digitável"),
    ),
    "comprovante_pagamento": (
        (r"\bCOMPROVANTE\s+DE\s+PAGAMENTO\b", 7, "Comprovante de pagamento"),
        (r"\bCOMPROVANTE\s+(?:DE\s+)?PIX\b", 7, "Comprovante Pix"),
        (r"\bTRANSACAO\s+CONCLUIDA\b", 2, "Transação concluída"),
    ),
    "recibo": (
        (r"\bRECIBO\s+DE\s+PAGAMENTO\b", 7, "Recibo de pagamento"),
        (r"\bRECIBO\b", 3, "Título de recibo"),
        (r"\bRECEBI(?:MOS)?\s+DE\b", 2, "Declaração de recebimento"),
    ),
    "contrato": (
        (r"\bCONTRATO\s+DE\s+(?:PRESTACAO|FORNECIMENTO|LOCACAO)\b", 5, "Título contratual"),
        (r"\bINSTRUMENTO\s+PARTICULAR\s+DE\s+CONTRATO\b", 6, "Instrumento particular"),
        (r"\bCONTRATANTE\b", 1, "Parte contratante"),
        (r"\bCONTRATADA\b", 1, "Parte contratada"),
    ),
}

SUBTIPOS = tuple(SINAIS) + ("nao_identificado",)

ROTULOS_SUBTIPOS = {
    "nfse": "NFS-e (serviços)",
    "danfe": "DANFE / NF-e (mercadorias)",
    "nfce": "NFC-e (consumidor)",
    "cte": "CT-e / DACTE (transporte)",
    "aditivo": "Aditivo contratual",
    "distrato": "Distrato contratual",
    "boleto": "Boleto bancário",
    "comprovante_pagamento": "Comprovante de pagamento",
    "recibo": "Recibo",
    "contrato": "Contrato",
    "nao_identificado": "Não identificado",
}

TIPO_COMPATIVEL = {
    "nfse": "Nota fiscal de serviço",
    "danfe": "Nota fiscal de produto (NF-e)",
    "contrato": "Contrato de prestação de serviços",
    "aditivo": "Aditivo contratual",
    "comprovante_pagamento": "Comprovante de pagamento",
}


def identificar_subtipo(texto: str) -> dict:
    """Identifica o subtipo provável do documento por sinais textuais verificáveis."""
    conteudo = normalizar_maiusculo((texto or "")[:20000])
    encontrados = []
    for subtipo, sinais in SINAIS.items():
        evidencias = []
        for expressao, peso, descricao in sinais:
            encontrado = re.search(expressao, conteudo)
            if encontrado:
                # Títulos no início do documento têm mais força do que
                # referências incidentais no corpo (ex.: contrato cita aditivo).
                bonus_titulo = 4 if encontrado.start() < 180 and peso >= 5 else 0
                evidencias.append((peso + bonus_titulo, descricao))
        if evidencias:
            encontrados.append((
                sum(peso for peso, _ in evidencias),
                subtipo,
                [descricao for _, descricao in evidencias],
            ))
    if not encontrados:
        return {
            "subtipo": "nao_identificado",
            "pontuacao": 0,
            "evidencias": [],
            "alternativas": [],
            "revisao_necessaria": True,
        }
    encontrados.sort(key=lambda r: (-r[0], r[1]))
    pontos, subtipo, evidencias = encontrados[0]
    segundo = encontrados[1][0] if len(encontrados) > 1 else 0
    alternativas = [x[1] for x in encontrados[1:3] if x[0] >= pontos - 3]
    return {
        "subtipo": subtipo,
        "pontuacao": pontos,
        "evidencias": evidencias,
        "alternativas": alternativas,
        "revisao_necessaria": bool(pontos < 5 or segundo > 0 and pontos - segundo < 3),
    }


def _chave_texto(texto: str) -> str:
    return "".join(ch for ch in normalizar_texto(texto or "") if ch.isalnum())


def verificar_integridade(pags: list[dict], todas: list[dict] | None = None) -> list[str]:
    """Detecta páginas repetidas, faltando pela numeração ('3 de 9') ou duplicadas no escaneamento."""
    problemas = []
    nums = [(p, extrair_basico(p["texto"] or "")["pag"]) for p in pags]
    com_num = [(p, k) for p, k in nums if k]
    if com_num:
        totais = [k[1] for _, k in com_num]
        n = max(set(totais), key=totais.count)
        vistos: dict[int, list] = {}
        for p, (k, tot) in com_num:
            if tot == n and 1 <= k <= n:
                vistos.setdefault(k, []).append(p["n"])
        for k, onde in sorted(vistos.items()):
            if len(onde) > 1:
                problemas.append(
                    f"Página repetida: a página {k} de {n} aparece {len(onde)} vezes (págs. {', '.join(map(str, onde))} do lote)"
                )
        faltam = [k for k in range(1, n + 1) if k not in vistos]
        sem_num = len(pags) - len(com_num)  # páginas ilegíveis podem ser justamente as que "faltam"
        if faltam and len(faltam) > sem_num and len(com_num) >= max(2, len(pags) // 2):
            lista = ", ".join(map(str, faltam[:6])) + ("…" if len(faltam) > 6 else "")
            problemas.append(
                f"Documento incompleto: falta{'m' if len(faltam) > 1 else ''} a{'s' if len(faltam) > 1 else ''} página{'s' if len(faltam) > 1 else ''} {lista} de {n}"
            )
    # Mesma folha escaneada duas vezes (texto praticamente igual, sem depender da numeração).
    chaves: dict[str, list] = {}
    for p in (todas or pags):
        c = _chave_texto(p["texto"])
        if len(c) >= 200:
            chaves.setdefault(c, []).append(p["n"])
    meus = {p["n"] for p in pags}
    for onde in chaves.values():
        if len(onde) > 1 and meus & set(onde[1:]):
            texto = f"Página escaneada duas vezes: o conteúdo das págs. {', '.join(map(str, onde))} do lote é igual"
            if not any(texto[:40] in x or "Página repetida" in x for x in problemas):
                problemas.append(texto)
    return problemas
