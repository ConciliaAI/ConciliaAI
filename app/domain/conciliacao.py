"""Regras puras de conciliação entre notas fiscais de serviço, contratos e aditivos."""
from __future__ import annotations

import re
from decimal import Decimal

from .monetario import limite_com_tolerancia, valor_registro

from .shared import (
    chave_nome,
    fmt_cnpj,
    formatar_brl,
    formatar_data_br,
    normalizar_texto,
)

REGRAS = {
    "SEM_CONTRATO": ("Fornecedor sem contrato", "critica"),
    "VALOR_DIVERGENTE": ("Valor acima do contratado", "alta"),
    "FORA_VIGENCIA": ("Nota fora da vigência do contrato", "alta"),
    "NOTA_DUPLICADA": ("Nota possivelmente duplicada", "alta"),
    "SERVICO_DIVERGENTE": ("Serviço diferente do contratado", "media"),
    "TOMADOR_DIVERGENTE": ("Nota emitida para outro tomador", "media"),
}

PALAVRAS_VAZIAS = {
    "servico",
    "servicos",
    "prestacao",
    "contrato",
    "mensal",
    "referente",
    "para",
    "com",
    "sem",
    "conforme",
    "periodo",
    "mes",
    "nota",
    "fiscal",
    "demais",
    "geral",
    "gerais",
}

MAPA_REGRAS_GABARITO = {
    "R02_VALOR_DIVERGENTE": "VALOR_DIVERGENTE",
    "ADITIVO_FORA_VIGENCIA": "VALOR_DIVERGENTE",
    "R04_SERVICO_DIVERGENTE": "SERVICO_DIVERGENTE",
    "R05_FORA_VIGENCIA": "FORA_VIGENCIA",
    "R07_DUPLICADA": "NOTA_DUPLICADA",
    "SEM_CONTRATO": "SEM_CONTRATO",
}


def palavras_servico(s: str) -> set[str]:
    """Radicais significativos da descrição de serviço."""
    return {
        w[:6]
        for w in re.findall(r"[a-z]{4,}", normalizar_texto(s or ""))
        if w not in PALAVRAS_VAZIAS
    }


def mesmo_servico(objeto: str, descricao: str) -> bool:
    """Há palavra em comum? Também compara sem espaços: o OCR cola palavras ('Servicosderecepcao')."""
    a, b = palavras_servico(objeto), palavras_servico(descricao)
    if a & b:
        return True
    colado_a = re.sub(r"[^a-z]", "", normalizar_texto(objeto))
    colado_b = re.sub(r"[^a-z]", "", normalizar_texto(descricao))
    return any(w in colado_a for w in b if len(w) >= 5) or any(w in colado_b for w in a if len(w) >= 5)


def no_periodo(dia, ini, fim) -> bool:
    """Verifica se uma data ISO está contida no intervalo [ini, fim]."""
    return bool(dia) and (not ini or dia >= ini) and (not fim or dia <= fim)


def contrato_da_nota(nota: dict, contratos: list[dict]) -> dict | None:
    """Seleciona o contrato mais aderente para uma nota do fornecedor."""
    candidatos = [c for c in contratos if c["cnpj_prestador"] == nota["cnpj_prestador"]]
    if not candidatos:
        return None
    if nota.get("contrato_ref"):
        ref = chave_nome(nota["contrato_ref"])
        for c in candidatos:
            if c["numero"] and chave_nome(c["numero"]) == ref:
                return c
    vigentes = [c for c in candidatos if no_periodo(nota["data_emissao"], c["vigencia_inicio"], c["vigencia_fim"])]
    escolha = vigentes or candidatos
    return sorted(escolha, key=lambda c: c["vigencia_fim"] or "", reverse=True)[0]


def aditivos_do_contrato(contrato: dict, aditivos: list[dict]) -> list[dict]:
    """Retorna os aditivos vinculados ao número do contrato ou ao fornecedor quando sem referência."""
    num = chave_nome(contrato["numero"] or "")
    return [
        a
        for a in aditivos
        if (num and chave_nome(a["contrato_ref"] or "") == num)
        or (not a["contrato_ref"] and a["cnpj_prestador"] == contrato["cnpj_prestador"])
    ]


def avaliar_nota(
    nota: dict,
    contratos: list[dict],
    aditivos: list[dict],
    notas: list[dict],
    tolerancia: float,
) -> tuple[list[tuple[str, str, str, str]], dict | None, str | None]:
    """Cruza uma nota com contratos, aditivos e demais notas. Devolve (divergências, contrato, observação)."""
    achados, obs = [], None
    nome = nota.get("nome_prestador") or fmt_cnpj(nota["cnpj_prestador"])
    # Duplicidade: mesmo prestador e mesmo número em outra nota.
    for outra in notas:
        if (
            outra["id"] != nota["id"]
            and outra["cnpj_prestador"] == nota["cnpj_prestador"]
            and outra["numero"] == nota["numero"]
            and ((outra["data_emissao"] or ""), outra["id"]) < ((nota["data_emissao"] or ""), nota["id"])
        ):
            achados.append((
                "NOTA_DUPLICADA",
                f"O número {nota['numero']} já aparece na nota emitida em {formatar_data_br(outra['data_emissao'])} pelo mesmo prestador.",
                "Número de nota único por prestador",
                f"Repete a nota de {formatar_data_br(outra['data_emissao'])} ({formatar_brl(outra['valor'])})",
            ))
            break
    c = contrato_da_nota(nota, contratos)
    if not c:
        achados.append((
            "SEM_CONTRATO",
            f"Não há contrato cadastrado para {nome} (CNPJ {fmt_cnpj(nota['cnpj_prestador'])}).",
            "Contrato ativo com o prestador",
            "Nenhum contrato encontrado",
        ))
        return achados, None, obs
    periodo = f"{formatar_data_br(c['vigencia_inicio'])} a {formatar_data_br(c['vigencia_fim'])}"
    if (
        (c["vigencia_inicio"] or c["vigencia_fim"])
        and nota["data_emissao"]
        and not no_periodo(nota["data_emissao"], c["vigencia_inicio"], c["vigencia_fim"])
    ):
        achados.append((
            "FORA_VIGENCIA",
            f"Nota emitida em {formatar_data_br(nota['data_emissao'])}, fora da vigência do contrato {c['numero'] or ''} ({periodo}).",
            f"Emissão entre {periodo}",
            formatar_data_br(nota["data_emissao"]),
        ))
    mensal = valor_registro(c, "valor_mensal")
    cobrado = valor_registro(nota, "valor")
    if mensal is not None and mensal != 0 and cobrado is not None:
        ads = aditivos_do_contrato(c, aditivos)
        vigentes = [
            a for a in ads
            if (valor_registro(a, "valor_adicional") or Decimal("0.00")) != 0
            and no_periodo(nota["data_emissao"], a["vigencia_inicio"], a["vigencia_fim"])
        ]
        fora = [
            a for a in ads
            if (valor_registro(a, "valor_adicional") or Decimal("0.00")) != 0
            and a not in vigentes
        ]
        base = limite_com_tolerancia(mensal, tolerancia)
        aditivos_valores = [valor_registro(a, "valor_adicional") for a in vigentes]
        limite = base + sum(aditivos_valores, Decimal("0.00"))
        if cobrado > limite:
            msg = f"A nota cobra {formatar_brl(cobrado)}, mas o contrato {c['numero'] or ''} prevê {formatar_brl(mensal)} por mês"
            if vigentes:
                msg += f" mais {formatar_brl(sum(aditivos_valores, Decimal('0.00')))} de aditivo vigente"
            msg += f". Diferença de {formatar_brl(cobrado - limite)}."
            if fora:
                a = fora[0]
                msg += (
                    f" O aditivo {a['numero'] or ''} (+{formatar_brl(valor_registro(a, 'valor_adicional'))}) não estava vigente "
                    f"na data da nota ({formatar_data_br(a['vigencia_inicio'])} a {formatar_data_br(a['vigencia_fim'])})."
                )
            esperado = f"Até {formatar_brl(limite)}" + (f" (com tolerância de {tolerancia:g}%)" if tolerancia else "")
            achados.append(("VALOR_DIVERGENTE", msg, esperado, formatar_brl(cobrado)))
        elif cobrado > base and vigentes:
            obs = (
                f"Valor acima do mensal coberto pelo aditivo {', '.join(a['numero'] or '' for a in vigentes)} "
                "(vigente na data da nota)."
            )
    if c["objeto"] and nota.get("descricao"):
        if not mesmo_servico(c["objeto"], nota["descricao"]):
            achados.append((
                "SERVICO_DIVERGENTE",
                f"A nota descreve “{nota['descricao']}”, mas o objeto do contrato é “{c['objeto']}”.",
                c["objeto"],
                nota["descricao"],
            ))
    if c["cnpj_tomador"] and nota.get("cnpj_tomador") and c["cnpj_tomador"] != nota["cnpj_tomador"]:
        achados.append((
            "TOMADOR_DIVERGENTE",
            f"A nota foi emitida para o CNPJ {fmt_cnpj(nota['cnpj_tomador'])}, mas o contratante é {fmt_cnpj(c['cnpj_tomador'])}.",
            fmt_cnpj(c["cnpj_tomador"]),
            fmt_cnpj(nota["cnpj_tomador"]),
        ))
    return achados, c, obs
