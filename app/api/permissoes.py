"""SEG.02 — matriz explícita de permissões para operações de negócio.

Não confiar no perfil mostrado pela interface. Toda operação sensível deve
consultar a matriz no servidor; perfis desconhecidos não recebem permissões.
"""
from __future__ import annotations

from ..core.errors import AuthorizationError

# Permissões nomeadas (negação por padrão), agrupadas pelo nível mínimo atual.
# O middleware continua responsável pelo isolamento conta/workspace.
OPERACOES: dict[str, frozenset[str]] = {
    "usuarios.criar": frozenset({"admin"}),
    "usuarios.convites.criar": frozenset({"admin"}),
    "usuarios.convites.listar": frozenset({"admin"}),
    "usuarios.convites.revogar": frozenset({"admin"}),
    "usuarios.perfil.alterar": frozenset({"admin"}),
    "usuarios.listar": frozenset({"admin"}),
    "usuarios.workspaces.ler": frozenset({"admin"}),
    "usuarios.workspaces.gerenciar": frozenset({"admin"}),
    "workspaces.criar": frozenset({"admin"}),
    "workspaces.configurar": frozenset({"admin"}),
    "workspaces.tipos.criar": frozenset({"admin"}),
    "avaliacao.executar": frozenset({"admin"}),
    "documentos.excluir": frozenset({"admin", "revisor"}),
    "documentos.decidir": frozenset({"admin", "revisor"}),
    "divergencias.decidir": frozenset({"admin", "revisor"}),
    "divergencias.avisar": frozenset({"admin", "revisor"}),
    "fornecedores.gravar": frozenset({"admin", "revisor"}),
    "conciliacao.executar": frozenset({"admin", "revisor"}),
    "envios.criar": frozenset({"admin", "revisor", "operador"}),
    "envios.pausar": frozenset({"admin", "revisor", "operador"}),
    "envios.retomar": frozenset({"admin", "revisor", "operador"}),
    "envios.cancelar": frozenset({"admin", "revisor", "operador"}),
    "envios.simular_falha": frozenset({"admin", "revisor", "operador"}),
    "avaliacao.exemplo": frozenset({"admin", "revisor", "operador"}),
    "sessao.encerrar_todas": frozenset({"admin", "revisor", "operador"}),
}


def operacao_autorizada(perfil: str | None, operacao: str) -> bool:
    """False para operação não cadastrada e para perfil desconhecido."""
    return perfil in OPERACOES.get(operacao, frozenset())


def validar_operacao(perfil: str | None, operacao: str) -> None:
    if not operacao_autorizada(perfil, operacao):
        raise AuthorizationError("Seu perfil não permite executar esta operação.")
