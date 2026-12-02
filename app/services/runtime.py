"""Gerenciamento de ciclo de vida e sinalização do trabalhador em segundo plano."""
from __future__ import annotations

import threading

from .. import pipeline

_trava_worker = threading.Lock()
trabalhador = pipeline.Trabalhador()
SEMAFORO_PESADO = threading.BoundedSemaphore(2)


def iniciar_trabalhador() -> None:
    global trabalhador
    with _trava_worker:
        if trabalhador.is_alive() and not trabalhador.parar.is_set():
            return
        if trabalhador.parar.is_set() or trabalhador._started.is_set():
            trabalhador = pipeline.Trabalhador()
        trabalhador.start()


def acordar_trabalhador() -> None:
    trabalhador.acordar.set()


def encerrar_trabalhador(timeout: float = 5.0) -> None:
    with _trava_worker:
        alvo = trabalhador
    alvo.encerrar(timeout=timeout)
