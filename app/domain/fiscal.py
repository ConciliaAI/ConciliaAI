"""Constantes e regras fiscais puras (NF-e/DANFE, NFC-e, CT-e e NFS-e)."""
from __future__ import annotations

from ..core.errors import DomainValidationError

TIPO_NOTA = "Nota fiscal de serviço"
TIPO_CONTRATO = "Contrato de prestação de serviços"
TIPO_ADITIVO = "Aditivo contratual"
TIPOS_FISCAIS = (TIPO_NOTA, TIPO_CONTRATO, TIPO_ADITIVO)

TIPO_NFE = "Nota fiscal de produto (NF-e)"

MODELOS_FISCAIS_SUPORTADOS = ("55", "65", "57")

REGRAS_DANFE = {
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


def validar_modelo_fiscal(modelo: str | None) -> str:
    """Valida filtro de modelo DF-e aceito nas consultas fiscais (55, 65 ou 57)."""
    valor = (modelo or "").strip()
    if valor and valor not in MODELOS_FISCAIS_SUPORTADOS:
        raise DomainValidationError("Modelo fiscal não suportado")
    return valor
