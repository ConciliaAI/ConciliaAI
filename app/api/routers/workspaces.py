"""Rotas de clientes (workspaces), painéis iniciais e configurações."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...services import workspace_service
from ..dependencies import exigir_operacao
from ..schemas.workspaces import CriarClienteRequest, NovoTipoRequest, SalvarConfigRequest

router = APIRouter(tags=["Workspaces e Configurações"])


@router.post("/api/clientes")
def cadastrar_cliente(corpo: CriarClienteRequest, u: dict = Depends(exigir_operacao("workspaces.criar"))):
    """Novo workspace (um cliente da empresa) dentro da conta de quem pediu."""
    return workspace_service.cadastrar_cliente(u["conta_id"], corpo.model_dump(exclude_unset=True))


@router.get("/api/ws/{ws}/resumo")
def resumo(ws: str):
    return workspace_service.obter_resumo(ws)


@router.get("/api/ws/{ws}/visao")
def visao(ws: str):
    """Números das 5 etapas: ingestão, identificação, classificação, validação e disponibilização."""
    return workspace_service.obter_visao(ws)


@router.get("/api/ws/{ws}/notificacoes")
def listar_notificacoes(ws: str):
    """Sino do topo: notas com problema, envios que pararam, dúvidas da leitura e IA fora do ar."""
    return workspace_service.listar_notificacoes(ws)


@router.get("/api/ws/{ws}/contagens")
def contagens(ws: str):
    """Números do menu lateral."""
    return workspace_service.obter_contagens(ws)


@router.get("/api/ws/{ws}/config")
def ler_config(ws: str):
    return workspace_service.ler_config(ws)


@router.post("/api/ws/{ws}/config")
def salvar_config(ws: str, corpo: SalvarConfigRequest, _: dict = Depends(exigir_operacao("workspaces.configurar"))):
    return workspace_service.salvar_config(ws, corpo.model_dump(exclude_unset=True))


@router.post("/api/ws/{ws}/tipos")
def novo_tipo(ws: str, corpo: NovoTipoRequest, _: dict = Depends(exigir_operacao("workspaces.tipos.criar"))):
    return workspace_service.criar_tipo_documento(ws, corpo.model_dump(exclude_unset=True))
