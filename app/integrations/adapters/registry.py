"""Registro explícito de adaptadores ERP suportados."""
from __future__ import annotations

from .generico import AdaptadorGenericoERP

_ADAPTADORES = {
    "generico": AdaptadorGenericoERP(),
}


def obter_adaptador(identificador: str = "generico"):
    """Retorna somente adaptadores registrados pelo código da aplicação."""
    try:
        return _ADAPTADORES[identificador]
    except KeyError:
        raise ValueError(f"Adaptador ERP não suportado: {identificador}") from None
