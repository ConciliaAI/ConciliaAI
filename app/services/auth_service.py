"""Serviço de autenticação, contas e usuários da empresa."""
from __future__ import annotations

from .. import auth, config, db, ia, seed
from ..core.errors import AuthorizationError, DomainValidationError
from .common import documentos_da_conta


def login(usuario, senha) -> tuple[str, dict]:
    return auth.entrar(usuario, senha)


def criar_conta(corpo: dict) -> tuple[str, dict]:
    """Cadastro de empresa nova: cria conta + primeiro usuário administrador e gera sessão."""
    if not config.CADASTRO_ABERTO:
        raise AuthorizationError("O cadastro de contas está fechado neste servidor.")
    empresa = corpo.get("empresa")
    if not isinstance(empresa, str) or not 2 <= len(empresa.strip()) <= 120:
        raise DomainValidationError("Informe o nome da empresa.")
    # Confere tudo antes de gravar: um cadastro recusado não deixa conta pela metade.
    auth.validar_usuario(corpo.get("usuario"), corpo.get("nome"), corpo.get("senha"), "admin")
    cid = seed.criar_conta(empresa.strip())
    try:
        publico = auth.criar_usuario(
            cid,
            corpo.get("usuario"),
            corpo.get("nome"),
            corpo.get("senha"),
            "admin",
        )
    except Exception:
        db.x("DELETE FROM contas WHERE id=?", (cid,))  # ex.: mesmo usuário cadastrado ao mesmo tempo
        raise
    token = auth.sessao_para(publico)
    return token, {**publico, "conta": {"id": cid, "nome": empresa.strip()}}


def listar_usuarios(conta_id: str) -> list[dict]:
    return db.q(
        "SELECT usuario, nome, perfil FROM usuarios WHERE conta_id=? ORDER BY nome",
        (conta_id,),
    )


def cadastrar_usuario(conta_id: str, corpo: dict) -> dict:
    return auth.criar_usuario(
        conta_id,
        corpo.get("usuario"),
        corpo.get("nome"),
        corpo.get("senha"),
        corpo.get("perfil") or "operador",
    )


def obter_estado(usuario: dict | None) -> dict:
    conta_id = auth.conta_do_usuario(usuario["usuario"]) if usuario else None
    conta = db.q("SELECT id, nome FROM contas WHERE id=?", (conta_id,), um=True) if conta_id else None
    if not conta:
        usuario = None
    return {
        "claude_configurado": config.ia_configurada(),
        "modelo": ia.resumo(),
        "ias": ia.estado(),
        "cadastro_aberto": config.CADASTRO_ABERTO,
        "acesso_livre": config.ACESSO_LIVRE,
        "usuario": {k: usuario[k] for k in ("usuario", "nome", "perfil")} if usuario else None,
        "conta": (
            {
                **conta,
                "documentos": documentos_da_conta(conta_id),
                "limite_documentos": config.LIMITE_DOCUMENTOS,
            }
            if usuario
            else None
        ),
        # Só os workspaces (clientes) da conta de quem entrou.
        "clientes": db.q("SELECT * FROM workspaces WHERE conta_id=? ORDER BY ordem", (conta_id,))
        if usuario
        else [],
    }
