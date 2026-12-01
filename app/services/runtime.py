"""Gerenciamento de ciclo de vida e sinalização do trabalhador em segundo plano."""
from __future__ import annotations

from .. import pipeline

trabalhador = pipeline.Trabalhador()


def iniciar_trabalhador() -> None:
    if not trabalhador.is_alive():
        trabalhador.start()


def acordar_trabalhador() -> None:
    trabalhador.acordar.set()
