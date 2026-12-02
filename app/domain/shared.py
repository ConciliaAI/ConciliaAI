"""Value Objects, validações e funções utilitárias puras do domínio."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

RE_DATA_BR = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
RE_DATA_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})")
RE_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")


def normalizar_texto(s: str | None) -> str:
    """Remove acentos (NFKD) e converte para minúsculas."""
    texto = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).lower()


def normalizar_maiusculo(s: str | None) -> str:
    """Remove acentos (NFKD) e converte para maiúsculas."""
    texto = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).upper()


def chave_nome(s: str | None) -> str:
    """Nome sem acento, pontuação e espaços: junta grafias diferentes."""
    return re.sub(r"[^a-z0-9]", "", normalizar_texto(s or ""))


def so_digitos(s) -> str:
    """Mantém apenas os dígitos numéricos de uma string."""
    return re.sub(r"\D", "", str(s or ""))


def cnpj_valido(cnpj) -> bool:
    """Valida os dígitos verificadores de um CNPJ (14 dígitos)."""
    d = so_digitos(cnpj)
    if len(d) != 14 or len(set(d)) == 1:
        return False
    for tam in (12, 13):
        pesos = (
            [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            if tam == 12
            else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        )
        resto = sum(int(a) * b for a, b in zip(d[:tam], pesos)) % 11
        if int(d[tam]) != (0 if resto < 2 else 11 - resto):
            return False
    return True


def fmt_cnpj(cnpj) -> str:
    """Formata um CNPJ de 14 dígitos no padrão XX.XXX.XXX/XXXX-XX."""
    d = so_digitos(cnpj)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else (cnpj or "")


def cpf_valido(s: str | None) -> bool:
    """Valida os dígitos verificadores de um CPF (11 dígitos)."""
    d = re.sub(r"\D", "", str(s or ""))
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        dv = sum(int(x) * (n + 1 - i) for i, x in enumerate(d[:n])) * 10 % 11 % 10
        if dv != int(d[n]):
            return False
    return True


def dv_chave_acesso(c43: str) -> str:
    """Calcula o dígito verificador módulo 11 (pesos 2..9) da chave de acesso de DF-e."""
    soma, peso = 0, 2
    for ch in reversed(c43):
        soma += int(ch) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def status_chave_acesso(chave: str | None, modelo: str | None = None) -> str:
    """Valida formato (44 dígitos), modelo opcional e dígito verificador da chave DF-e."""
    if not chave or not re.fullmatch(r"\d{44}", chave):
        return "ausente_ou_invalida"
    if modelo is not None and chave[20:22] != modelo:
        return "modelo_divergente"
    return "valida" if dv_chave_acesso(chave[:43]) == chave[43] else "digito_verificador_invalido"


def parse_valor_monetario(s) -> float | None:
    """Converte 'R$ 4.000,00' -> 4000.0 e '4000.00' -> 4000.0."""
    if s is None:
        return None
    t = re.sub(r"[^\d,.\-]", "", str(s))
    if not re.search(r"\d", t):
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def formatar_brl(v) -> str:
    """Formata um número no padrão monetário brasileiro (R$ X.XXX,XX)."""
    if v is None:
        return "—"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def extrair_datas_iso(s) -> list[str]:
    """Todas as datas do texto, em ordem, no formato AAAA-MM-DD."""
    achadas = []
    # Sem \b: o OCR cola palavras nas datas ("01/01/2026a 31/12/2026").
    for m in re.finditer(r"(?<!\d)\d{2}/\d{2}/\d{4}(?!\d)|(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", str(s or "")):
        t = m.group(0)
        b = RE_DATA_BR.match(t)
        iso = f"{b.group(3)}-{b.group(2)}-{b.group(1)}" if b else t[:10]
        try:
            date.fromisoformat(iso)
            achadas.append(iso)
        except ValueError:
            pass
    return achadas


def primeira_data_iso(s) -> str | None:
    """Retorna a primeira data encontrada em formato ISO AAAA-MM-DD."""
    datas_encontradas = extrair_datas_iso(s)
    return datas_encontradas[0] if datas_encontradas else None


def parse_competencia(s) -> str | None:
    """Extrai competência no formato AAAA-MM a partir de AAAA-MM ou MM/AAAA."""
    t = str(s or "")
    m = re.search(r"\b(\d{4})-(\d{2})\b", t) or None
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"\b(\d{2})/(\d{4})\b", t)
    return f"{m.group(2)}-{m.group(1)}" if m else None


def formatar_data_br(iso: str | None) -> str:
    """Converte data ISO AAAA-MM-DD para DD/MM/AAAA."""
    if not iso:
        return "—"
    try:
        d = date.fromisoformat(iso[:10])
        return d.strftime("%d/%m/%Y")
    except ValueError:
        return iso
