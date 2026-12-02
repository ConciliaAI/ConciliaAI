"""DADOS.02 — modelo fiscal canônico versionado, sem substituir parsers existentes.

O contrato externo dos endpoints segue inalterado. Somente dados previamente
protegidos entram no registro canônico; o XML original continua no cofre.
"""
from __future__ import annotations

from .monetario import texto_dinheiro

VERSAO = "1.0"


def normalizar(tipo: str, campos: dict, *, proveniencia: dict | None = None,
               sha256: str | None = None) -> dict:
    """Transpõe famílias distintas para chaves estáveis (sem campos inventados)."""
    if tipo in ("nfe", "nfce", "cte"):
        c = campos.get("campos") or {}
        origem = campos.get("proveniencia") or {}
        emissor = c.get("emitente") or c.get("remetente") or {}
        destinatario = c.get("destinatario") or {}
        total = c.get("valor_total")
        return {
            "versao": VERSAO, "familia": tipo, "modelo": campos.get("modelo"),
            "numero": c.get("numero"), "emissao": c.get("emissao"),
            "chave": c.get("chave_acesso"),
            "emitente": {"cnpj": emissor.get("cnpj"), "nome": emissor.get("nome")},
            "destinatario": {"cnpj": destinatario.get("cnpj"), "nome": destinatario.get("nome")},
            "valores": {"total": texto_dinheiro(total)},
            "itens": campos.get("itens") or [],
            "proveniencia": origem, "sha256": sha256 or campos.get("sha256"),
            "avisos": campos.get("avisos") or [],
        }
    if tipo not in ("nfse", "contrato", "aditivo"):
        raise ValueError("Família canônica não suportada")
    campo_valor = {"nfse": "valor", "contrato": "valor_mensal", "aditivo": "valor_adicional"}[tipo]
    valor_principal = campos.get(campo_valor + "_decimal")
    if valor_principal is None:
        valor_principal = campos.get(campo_valor)
    liquido = campos.get("valor_liquido_decimal")
    if liquido is None:
        liquido = campos.get("valor_liquido")
    return {
        "versao": VERSAO, "familia": tipo, "modelo": "nfse" if tipo == "nfse" else None,
        "numero": campos.get("numero"), "emissao": campos.get("data_emissao"),
        "chave": campos.get("chave"),
        "emitente": {"cnpj": campos.get("cnpj_prestador"), "nome": campos.get("nome_prestador")},
        "destinatario": {"cnpj": campos.get("cnpj_tomador")},
        "valores": {"total": texto_dinheiro(valor_principal),
                    "liquido": texto_dinheiro(liquido) if tipo == "nfse" else None},
        "referencia_contrato": campos.get("contrato_ref"),
        "proveniencia": proveniencia or {}, "sha256": sha256,
        "avisos": [],
    }
