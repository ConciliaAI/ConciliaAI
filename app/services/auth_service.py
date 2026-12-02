"""Serviço de autenticação, contas e usuários da empresa."""
from __future__ import annotations

from .. import auth, config, db, ia, seed
from ..core.errors import AuthorizationError, DomainValidationError
from .workspace_acl import listar_permitidos


def login(usuario, senha) -> tuple[str, dict]:
    return auth.entrar(usuario, senha)


def criar_conta(corpo: dict) -> tuple[str, dict]:
    """Cadastro de empresa nova: cria conta + primeiro usuário administrador e gera sessão."""
    if not config.CADASTRO_ABERTO:
        raise AuthorizationError("O cadastro de contas está fechado neste servidor.")
    empresa = corpo.get("empresa")
    if not isinstance(empresa, str) or not 2 <= len(empresa.strip()) <= 120:
        raise DomainValidationError("Informe o nome da empresa.")
    empresa_limpa = empresa.strip()

    def _criar(_conn):
        # Confere tudo antes de gravar e executa atomicamente: nunca deixa conta pela metade.
        auth.validar_usuario(corpo.get("usuario"), corpo.get("nome"), corpo.get("senha"), "admin")
        cid = seed.criar_conta(empresa_limpa)
        publico = auth.criar_usuario(
            cid,
            corpo.get("usuario"),
            corpo.get("nome"),
            corpo.get("senha"),
            "admin",
        )
        return cid, publico

    try:
        cid, publico = db.transacao(_criar)
    except Exception as erro:
        if type(erro).__name__ in ("IntegrityError", "UniqueViolation"):
            raise DomainValidationError("Esse usuário já existe. Escolha outro.") from None
        raise
    token = auth.sessao_para(publico)
    return token, {**publico, "conta": {"id": cid, "nome": empresa_limpa}}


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
    permitidos = listar_permitidos({**usuario, "conta_id": conta_id}) if usuario else []
    # Não divulgar nem contagens globais de clientes ocultos por política.
    quantidade_documentos = (
        db.q("SELECT COUNT(*) c FROM docs WHERE ws=?", (permitidos[0]["id"],), um=True)["c"]
        if len(permitidos) == 1 else
        sum(db.q("SELECT COUNT(*) c FROM docs WHERE ws=?", (w["id"],), um=True)["c"]
            for w in permitidos)
    )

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
                "documentos": quantidade_documentos,
                "limite_documentos": config.LIMITE_DOCUMENTOS,
            }
            if usuario
            else None
        ),
        # Só os workspaces (clientes) da conta de quem entrou.
        "clientes": permitidos,
    }
