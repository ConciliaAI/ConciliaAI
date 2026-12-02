"""DADOS.03 — valores monetários exatos nas operações críticas.

API legada continua recebendo floats do SQLite/Postgres; internamente, todos os
cálculos passam por Decimal(str(...)) e são quantizados em centavos.
Novos registros guardam também representação textual exata em colunas aditivas.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from ..core.errors import DomainValidationError

CENTAVO = Decimal("0.01")
CEM = Decimal("100")


def decimal_exato(valor, *, obrigatorio: bool = False) -> Decimal | None:
    if valor is None or valor == "":
        if obrigatorio:
            raise DomainValidationError("Valor monetário obrigatório.")
        return None
    if isinstance(valor, bool):
        raise DomainValidationError("Valor monetário inválido.")
    try:
        if isinstance(valor, str):
            texto = valor.strip()
            if "R$" in texto or "," in texto:
                texto = re.sub(r"[^0-9,.\-]", "", texto).replace(".", "").replace(",", ".")
            valor = texto
        d = Decimal(str(valor))
        if not d.is_finite():
            raise ValueError()
        return d
    except (InvalidOperation, ValueError, TypeError):
        raise DomainValidationError("Valor monetário inválido.") from None


def dinheiro(valor, *, obrigatorio: bool = False) -> Decimal | None:
    d = decimal_exato(valor, obrigatorio=obrigatorio)
    return d.quantize(CENTAVO, rounding=ROUND_HALF_UP) if d is not None else None


def texto_dinheiro(valor) -> str | None:
    d = dinheiro(valor)
    return format(d, ".2f") if d is not None else None


def valor_registro(registro: dict, campo: str) -> Decimal | None:
    """Prefere a coluna textual canônica, com fallback para o banco legado."""
    return dinheiro(registro.get(campo + "_decimal") if registro.get(campo + "_decimal") is not None
                    else registro.get(campo))


def limite_com_tolerancia(mensal, porcentagem, aditivos=()) -> Decimal:
    base = dinheiro(mensal, obrigatorio=True)
    taxa = decimal_exato(porcentagem, obrigatorio=True)
    if taxa < 0 or taxa > 100:
        raise DomainValidationError("Tolerância precisa estar entre 0 e 100%.")
    tolerado = (base * (CEM + taxa) / CEM).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    return tolerado + sum((dinheiro(a, obrigatorio=True) for a in aditivos), Decimal("0.00"))
