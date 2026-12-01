"""Subtipos identificados por sinais verificáveis no texto de PDF, imagem ou OCR.

Fachada de compatibilidade para as regras puras em `app.domain.documentos`.
"""
from __future__ import annotations

from .domain.documentos import (
    ROTULOS_SUBTIPOS,
    SINAIS,
    SUBTIPOS,
    TIPO_COMPATIVEL,
    identificar_subtipo,
)
from .domain.shared import normalizar_maiusculo as normalizar

__all__ = [
    "ROTULOS_SUBTIPOS",
    "SINAIS",
    "SUBTIPOS",
    "TIPO_COMPATIVEL",
    "identificar_subtipo",
    "normalizar",
]
