"""Enumerações e máquinas de estado puras dos domínios do Concilia AI."""
from __future__ import annotations

from enum import StrEnum

from ..core.errors import DomainValidationError


class PerfilUsuario(StrEnum):
    """Perfis hierárquicos de acesso."""

    ADMIN = "admin"
    REVISOR = "revisor"
    OPERADOR = "operador"


HIERARQUIA_PERFIS: dict[str, int] = {
    PerfilUsuario.ADMIN.value: 3,
    PerfilUsuario.REVISOR.value: 2,
    PerfilUsuario.OPERADOR.value: 1,
}

NOMES_PERFIS: dict[str, str] = {
    PerfilUsuario.ADMIN.value: "Administrador",
    PerfilUsuario.REVISOR.value: "Revisor",
    PerfilUsuario.OPERADOR.value: "Operador",
}


def perfil_autorizado(perfil_atual: str | None, perfil_minimo: str) -> bool:
    """Verifica se o perfil informado atende ao nível mínimo exigido."""
    return HIERARQUIA_PERFIS.get(perfil_atual or "", 0) >= HIERARQUIA_PERFIS[perfil_minimo]


class EnvioStatus(StrEnum):
    """Estados do ciclo de vida de um envio."""

    RECEBENDO = "recebendo"
    FILA = "fila"
    PROCESSANDO = "processando"
    PAUSADO = "pausado"
    FALHOU = "falhou"
    CONCLUIDO = "concluido"
    RECUSADO = "recusado"
    CANCELADO = "cancelado"


TRANSICOES_ENVIO: dict[EnvioStatus, frozenset[EnvioStatus]] = {
    EnvioStatus.RECEBENDO: frozenset({
        EnvioStatus.FILA,
        EnvioStatus.CONCLUIDO,
        EnvioStatus.RECUSADO,
    }),
    EnvioStatus.FILA: frozenset({
        EnvioStatus.PROCESSANDO,
        EnvioStatus.PAUSADO,
        EnvioStatus.CANCELADO,
        EnvioStatus.FALHOU,
    }),
    EnvioStatus.PROCESSANDO: frozenset({
        EnvioStatus.CONCLUIDO,
        EnvioStatus.PAUSADO,
        EnvioStatus.FALHOU,
        EnvioStatus.CANCELADO,
        EnvioStatus.FILA,
    }),
    EnvioStatus.PAUSADO: frozenset({
        EnvioStatus.FILA,
        EnvioStatus.CANCELADO,
    }),
    EnvioStatus.FALHOU: frozenset({
        EnvioStatus.FILA,
        EnvioStatus.CANCELADO,
    }),
    EnvioStatus.CONCLUIDO: frozenset(),
    EnvioStatus.RECUSADO: frozenset(),
    EnvioStatus.CANCELADO: frozenset(),
}

ESTADOS_ENVIO_CANCELAVEIS = frozenset({
    EnvioStatus.FILA.value,
    EnvioStatus.PROCESSANDO.value,
    EnvioStatus.PAUSADO.value,
    EnvioStatus.FALHOU.value,
})

ESTADOS_ENVIO_RETOMAVEIS = frozenset({
    EnvioStatus.FALHOU.value,
    EnvioStatus.PAUSADO.value,
})

ESTADOS_ENVIO_ATIVOS = frozenset({
    EnvioStatus.RECEBENDO.value,
    EnvioStatus.FILA.value,
    EnvioStatus.PROCESSANDO.value,
    EnvioStatus.PAUSADO.value,
    EnvioStatus.FALHOU.value,
})


def pode_cancelar_envio(status: str | None) -> bool:
    """Retorna True se o envio ainda pode ser cancelado."""
    return (status or "") in ESTADOS_ENVIO_CANCELAVEIS


def pode_retomar_envio(status: str | None) -> bool:
    """Retorna True se o envio pode ser recolocado na fila para retomada."""
    return (status or "") in ESTADOS_ENVIO_RETOMAVEIS


def validar_transicao_envio(atual: str, destino: str) -> EnvioStatus:
    """Valida a transição de estado do envio e retorna o novo status."""
    try:
        origem = EnvioStatus(atual)
        alvo = EnvioStatus(destino)
    except ValueError as exc:
        raise DomainValidationError(f"Estado de envio inválido: {exc}") from None
    if alvo not in TRANSICOES_ENVIO[origem]:
        raise DomainValidationError(f"Transição de envio inválida: {origem.value} -> {alvo.value}.")
    return alvo


class DocumentoStatus(StrEnum):
    """Estados de revisão de um documento separado."""

    REVISAO = "revisao"
    CONFIRMADO = "confirmado"
    AGUARDANDO = "aguardando"


class AcaoDocumento(StrEnum):
    """Ações humanas permitidas na fila de revisão documental."""

    CORRIGIR_SUBTIPO = "corrigir_subtipo"
    CONFIRMAR = "confirmar"
    DIVIDIR = "dividir"
    JUNTAR = "juntar"
    PEDIR = "pedir"
    REPROCESSAR = "reprocessar"


class DivergenciaStatus(StrEnum):
    """Estados de decisão sobre uma divergência."""

    ABERTA = "aberta"
    APROVADA = "aprovada"
    REJEITADA = "rejeitada"


class AcaoDivergencia(StrEnum):
    """Ações humanas sobre uma divergência de conciliação."""

    APROVAR = "aprovar"
    REJEITAR = "rejeitar"
    REABRIR = "reabrir"


_MAPA_DECISAO_DIVERGENCIA: dict[str, DivergenciaStatus] = {
    AcaoDivergencia.APROVAR.value: DivergenciaStatus.APROVADA,
    AcaoDivergencia.REJEITAR.value: DivergenciaStatus.REJEITADA,
    AcaoDivergencia.REABRIR.value: DivergenciaStatus.ABERTA,
}


def resolver_status_divergencia(acao: str | None) -> DivergenciaStatus:
    """Traduz uma ação humana em status de divergência ou levanta DomainValidationError."""
    status = _MAPA_DECISAO_DIVERGENCIA.get(acao or "")
    if status is None:
        raise DomainValidationError("Ação desconhecida")
    return status


def validar_decisao_divergencia(
    acao: str | None, comentario: str | None = None
) -> tuple[DivergenciaStatus, str]:
    """Valida ação e comentário obrigatório na rejeição de divergência."""
    status = resolver_status_divergencia(acao)
    comentario_limpo = (comentario or "").strip() if isinstance(comentario, str) or comentario is None else str(comentario).strip()
    if status == DivergenciaStatus.REJEITADA and len(comentario_limpo) < 3:
        raise DomainValidationError(
            "Escreva o motivo da rejeição. Ele vai para o relatório do fornecedor."
        )
    return status, comentario_limpo


class ReservaIdempotenciaStatus(StrEnum):
    """Estados de reserva idempotente na integração ERP."""

    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    INDETERMINADO = "indeterminado"


def pode_desbloquear_reserva(status: str | None, envio_id) -> bool:
    """Apenas reserva indeterminada sem envio associado pode ser desbloqueada."""
    return envio_id is None and status == ReservaIdempotenciaStatus.INDETERMINADO.value
