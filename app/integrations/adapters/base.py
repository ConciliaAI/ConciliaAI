"""Contrato interno dos adaptadores ERP."""
from __future__ import annotations

from typing import Any, Mapping, Protocol


class AdaptadorERP(Protocol):
    """Converte dados canônicos do ConciliaAI para um contrato de integração."""

    identificador: str
    versao: str

    def serializar_resultados(self, dados: Mapping[str, Any]) -> dict[str, Any]:
        """Retorna apenas campos previstos no contrato público do adaptador."""
        ...
