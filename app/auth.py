"""Login com perfis (admin, revisor, operador).

- Senhas guardadas com PBKDF2-SHA256 e sal.
- Sessão em cookie HttpOnly assinado com HMAC (também vale para imagens e downloads).
- Perfis:  operador -> envia e consulta | revisor -> + decide pendências e revela dados
           admin    -> + configurações, tipos de documento, workspaces, usuários e avaliação.
- Cada usuário pertence a uma conta (a empresa) e só enxerga os workspaces dela.
"""
import re
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from fastapi import Request

from . import db
from . import config
from .config import DADOS
from .core.errors import (
    AuthenticationError,
    AuthorizationError,
    DomainValidationError,
    ErrorCode,
    RateLimitError,
)
from .domain.estados import (
    HIERARQUIA_PERFIS as PERFIS,
    NOMES_PERFIS as NOMES,
    perfil_autorizado,
)
from .seed import CONTA_DEMO

# Senhas legadas de demonstração não podem ser usadas por contas reais em produção.
SENHAS_DEMONSTRACAO = frozenset({"admin123", "revisor123", "operador123"})

COOKIE = "concilia_sessao"
DURACAO = 12 * 3600
RENOVAR_APOS = 10 * 3600
LIMITE_ABSOLUTO = 24 * 3600


def _agora_sessao() -> float:
    return time.time()


def _inicio_sessao(dados: dict) -> float:
    """Cookies antigos tinham apenas expiração de 12 horas."""
    return float(dados.get("inicio", float(dados["exp"]) - DURACAO))


def _fim_absoluto(dados: dict) -> float:
    return min(float(dados.get("abs_exp", _inicio_sessao(dados) + LIMITE_ABSOLUTO)),
               _inicio_sessao(dados) + LIMITE_ABSOLUTO)


def _segredo() -> bytes:
    s = os.environ.get("CONCILIA_SEGREDO", "").strip()
    if s:
        return s.encode()
    arq = DADOS / "segredo.txt"
    if not arq.exists():
        arq.write_text(secrets.token_hex(32), encoding="utf-8")
    return arq.read_text(encoding="utf-8").strip().encode()


def hash_senha(senha: str, sal: bytes | None = None) -> str:
    sal = sal or secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", senha.encode(), sal, 200_000)
    return f"{sal.hex()}${h.hex()}"


def confere_senha(senha: str, guardado: str) -> bool:
    try:
        sal, h = guardado.split("$")
        return hmac.compare_digest(hash_senha(senha, bytes.fromhex(sal)).split("$")[1], h)
    except ValueError:
        return False


def criar_usuarios_padrao():
    """Cria usuários demonstrativos exclusivamente fora de produção."""
    if config.PRODUCAO:
        return  # Nunca cria nem altera credenciais demonstrativas em produção.
    padrao = {"admin": ("Administrador", "admin123"), "revisor": ("Revisora", "revisor123"),
              "operador": ("Operador", "operador123")}
    sem_env = [u for u in padrao if not os.environ.get(f"CONCILIA_SENHA_{u.upper()}", "").strip()]
    if sem_env:
        print(f"ATENÇÃO: {', '.join(sem_env)} sem senha no .env: valem as senhas de demonstração (ex.: admin123). "
              "Defina CONCILIA_SENHA_* antes de abrir o sistema na rede.")
    for usuario, (nome, senha) in padrao.items():
        do_env = os.environ.get(f"CONCILIA_SENHA_{usuario.upper()}", "").strip()
        atual = db.q("SELECT senha_hash FROM usuarios WHERE usuario=?", (usuario,), um=True)
        if not atual:
            db.x("INSERT INTO usuarios(usuario, nome, perfil, senha_hash, conta_id) VALUES(?,?,?,?,?)",
                 (usuario, nome, usuario, hash_senha(do_env or senha), CONTA_DEMO))
        elif do_env and not confere_senha(do_env, atual["senha_hash"]):
            # Senha trocada no .env: vale na próxima vez que o sistema abrir (antes, só valia num banco novo).
            db.x("UPDATE usuarios SET senha_hash=? WHERE usuario=?", (hash_senha(do_env), usuario))


def validar_usuario(usuario, nome, senha, perfil="operador") -> tuple[str, str]:
    """Confere os dados de um usuário novo sem gravar nada. Devolve (usuario, nome) já normalizados."""
    if not all(isinstance(v, str) for v in (usuario, nome, senha)):
        raise DomainValidationError("Informe nome, usuário e senha.")
    usuario, nome = usuario.strip().lower(), nome.strip()
    if not re.fullmatch(r"[a-z0-9._@-]{3,60}", usuario):
        raise DomainValidationError("O usuário deve ter de 3 a 60 letras sem acento, números, ponto, hífen ou @.")
    if len(nome) < 2:
        raise DomainValidationError("Informe o nome da pessoa.")
    if len(senha) < 8:
        raise DomainValidationError("A senha precisa ter pelo menos 8 caracteres.")
    if config.PRODUCAO and senha in SENHAS_DEMONSTRACAO:
        raise DomainValidationError("Não é permitido usar uma senha demonstrativa em produção.")
    if perfil not in PERFIS:
        raise DomainValidationError("Perfil inválido.")
    if db.q("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)):
        raise DomainValidationError("Esse usuário já existe. Escolha outro.")
    return usuario, nome


def criar_usuario(conta_id: str, usuario, nome, senha, perfil="operador") -> dict:
    """Cadastra um usuário numa conta. O login é único no sistema inteiro."""
    def _inserir(_conn):
        u_norm, n_norm = validar_usuario(usuario, nome, senha, perfil)
        db.x(
            "INSERT INTO usuarios(usuario, nome, perfil, senha_hash, conta_id) VALUES(?,?,?,?,?)",
            (u_norm, n_norm, perfil, hash_senha(senha), conta_id),
        )
        return {"usuario": u_norm, "nome": n_norm, "perfil": perfil}

    try:
        return db.transacao(_inserir)
    except Exception as erro:
        if type(erro).__name__ in ("IntegrityError", "UniqueViolation"):
            raise DomainValidationError("Esse usuário já existe. Escolha outro.") from None
        raise


def conta_do_usuario(usuario: str) -> str | None:
    r = db.q("SELECT conta_id FROM usuarios WHERE usuario=?", (usuario,), um=True)
    return r["conta_id"] if r else None


def _versao_sessao(usuario: str) -> int:
    """Versão vigente da sessão; usuários antigos começam na versão zero."""
    r = db.q("SELECT versao FROM versoes_sessao_usuario WHERE usuario=?", (usuario,), um=True)
    return int(r["versao"]) if r else 0


def sessao_para(publico: dict, *, inicio: float | None = None) -> str:
    """Expiração deslizante de 12h sem ultrapassar 24h desde o login inicial."""
    agora = _agora_sessao()
    inicio = agora if inicio is None else inicio
    fim = inicio + LIMITE_ABSOLUTO
    if agora >= fim:
        raise AuthenticationError("Prazo máximo da sessão encerrado. Entre novamente.",
                                  code=ErrorCode.AUTH_REQUIRED)
    return _assinar({**publico, "inicio": inicio, "emitido_em": agora,
                    "abs_exp": fim, "exp": min(agora + DURACAO, fim),
                    "sid": secrets.token_hex(16),
                    "sv": _versao_sessao(publico["usuario"])})


def metadados_sessao(token: str) -> dict:
    """Prazos públicos, nunca retorna cookie ou SID."""
    dados = _ler(token)
    if not dados:
        raise AuthenticationError("Sessão inválida ou expirada.", code=ErrorCode.AUTH_REQUIRED)
    return {"expira_em": dados["exp"],
            "renovar_em": float(dados.get("emitido_em", _inicio_sessao(dados))) + RENOVAR_APOS,
            "limite_absoluto_em": _fim_absoluto(dados)}


def status_sessao(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    dados = _ler(token) if token else None
    if not dados:
        raise AuthenticationError("Sessão inválida.", code=ErrorCode.AUTH_REQUIRED)
    conta = conta_do_usuario(dados["usuario"])
    if not conta or (config.PRODUCAO and conta == CONTA_DEMO):
        raise AuthenticationError("Sessão inválida.", code=ErrorCode.AUTH_REQUIRED)
    return metadados_sessao(token)


def max_age_cookie(token: str) -> int:
    prazo = metadados_sessao(token)["expira_em"]
    return max(1, min(DURACAO, int(prazo - _agora_sessao() + 0.999)))


def encerrar_todas_sessoes(usuario: str) -> None:
    """Invalida as sessões antigas do usuário, preservando as de outras pessoas.

    A nova versão fica no banco compartilhado (SQLite ou PostgreSQL).
    Até cookies legados sem sv pertencem à versão zero.
    """
    def revogar(_conn):
        db.x("INSERT OR IGNORE INTO versoes_sessao_usuario(usuario, versao) VALUES(?, 0)", (usuario,))
        alteradas = db.alterar(
            "UPDATE versoes_sessao_usuario SET versao=versao+1 WHERE usuario=?",
            (usuario,),
        )
        if alteradas != 1:
            raise AuthenticationError("Usuário não encontrado.", code=ErrorCode.AUTH_REQUIRED)

    db.transacao(revogar)


def _assinar(dados: dict) -> str:
    corpo = base64.urlsafe_b64encode(json.dumps(dados).encode()).decode()
    assinatura = hmac.new(_segredo(), corpo.encode(), hashlib.sha256).hexdigest()
    return f"{corpo}.{assinatura}"


def _ler(token: str) -> dict | None:
    try:
        corpo, assinatura = token.rsplit(".", 1)
    except ValueError:
        return None
    certo = hmac.new(_segredo(), corpo.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(certo, assinatura):
        return None
    dados = json.loads(base64.urlsafe_b64decode(corpo.encode()))
    if dados.get("exp", 0) <= _agora_sessao() or _fim_absoluto(dados) <= _agora_sessao():
        return None
    if not dados.get("usuario") or dados.get("sv", 0) != _versao_sessao(dados["usuario"]):
        return None
    if dados.get("sid") and db.q("SELECT 1 FROM sessoes_encerradas WHERE sid=?", (dados["sid"],)):
        return None  # a pessoa clicou em "Sair": o cookie copiado antes não vale mais
    return dados


# Tentativas de login: depois de LIMITE_TENTATIVAS erros seguidos, o usuário espera BLOQUEIO_SEGUNDOS.
LIMITE_TENTATIVAS = 5
BLOQUEIO_SEGUNDOS = 5 * 60
_erros_login: dict[str, list[float]] = {}
_trava_login = threading.Lock()


def _limpar_erros_expirados(agora: float) -> None:
    if len(_erros_login) <= 256:
        return
    expirados = [k for k, ts in _erros_login.items() if not any(agora - t < BLOQUEIO_SEGUNDOS for t in ts)]
    for k in expirados:
        _erros_login.pop(k, None)


def entrar(usuario, senha) -> tuple[str, dict]:
    if not isinstance(usuario, str) or not isinstance(senha, str):
        raise DomainValidationError("Informe usuário e senha.")
    usuario = usuario.strip().lower()
    agora = time.time()
    with _trava_login:
        _limpar_erros_expirados(agora)
        recentes = [t for t in _erros_login.get(usuario, []) if agora - t < BLOQUEIO_SEGUNDOS]
        if recentes:
            _erros_login[usuario] = recentes
        else:
            _erros_login.pop(usuario, None)
        if len(recentes) >= LIMITE_TENTATIVAS:
            espera = int(BLOQUEIO_SEGUNDOS - (agora - recentes[0])) // 60 + 1
            raise RateLimitError(f"Muitas tentativas erradas. Tente de novo em {espera} min.")
    u = db.q("SELECT * FROM usuarios WHERE usuario=?", (usuario,), um=True)
    if not u or (config.PRODUCAO and (
        u["conta_id"] == CONTA_DEMO or senha in SENHAS_DEMONSTRACAO
    )) or not confere_senha(senha, u["senha_hash"]):
        with _trava_login:
            atual = [t for t in _erros_login.get(usuario, []) if agora - t < BLOQUEIO_SEGUNDOS]
            _erros_login[usuario] = [*atual, agora]
        raise AuthenticationError("Usuário ou senha incorretos.", code=ErrorCode.AUTH_INVALID_CREDENTIALS)
    with _trava_login:
        _erros_login.pop(usuario, None)
    publico = {"usuario": u["usuario"], "nome": u["nome"], "perfil": u["perfil"]}
    return sessao_para(publico), publico


def renovar_sessao(request: Request) -> str:
    """Rotaciona a sessão: invalida atomicamente o SID antigo e cria outro.

    Evita que duas renovações concorrentes reaproveitem o mesmo token.
    A sessão nova tem duração fixa de DURACAO, contada da renovação.
    """
    token = request.cookies.get(COOKIE)
    dados = _ler(token) if token else None
    if not dados or not dados.get("sid") or not dados.get("usuario"):
        raise AuthenticationError(
            "Sessão inválida ou expirada. Entre novamente.",
            code=ErrorCode.AUTH_REQUIRED,
        )
    if config.PRODUCAO and conta_do_usuario(dados["usuario"]) == CONTA_DEMO:
        raise AuthenticationError("Sessão demonstrativa não permitida.", code=ErrorCode.AUTH_REQUIRED)
    # Conservar dados atuais da pessoa no banco, em vez de reemitir perfis
    # antigos que possam ter permanecido no cookie.
    atual = db.q(
        "SELECT usuario, nome, perfil FROM usuarios WHERE usuario=?",
        (dados["usuario"],), um=True,
    )
    if not atual:
        raise AuthenticationError("Usuário não encontrado.", code=ErrorCode.AUTH_REQUIRED)

    def rotacionar(conn):
        # Revogação global pode ocorrer entre a leitura do cookie e a transação.
        if dados.get("sv", 0) != _versao_sessao(dados["usuario"]):
            raise AuthenticationError("Sessão revogada.", code=ErrorCode.AUTH_REQUIRED)
        cur = conn.execute(
            """INSERT OR IGNORE INTO sessoes_encerradas(sid, exp)
               VALUES(?,?)""",
            (dados["sid"], dados["exp"]),
        )
        if cur.rowcount != 1:
            raise AuthenticationError("Sessão já renovada ou encerrada.", code=ErrorCode.AUTH_REQUIRED)
        return sessao_para(dict(atual), inicio=_inicio_sessao(dados))

    return db.transacao(rotacionar)


def sair(request: Request):
    """Encerra a sessão do cookie: o token deixa de valer mesmo que alguém tenha copiado."""
    token = request.cookies.get(COOKIE)
    dados = _ler(token) if token else None
    if dados and dados.get("sid"):
        db.x("INSERT OR IGNORE INTO sessoes_encerradas(sid, exp) VALUES(?,?)", (dados["sid"], dados["exp"]))
        db.x("DELETE FROM sessoes_encerradas WHERE exp < ?", (time.time(),))


def usuario_livre() -> dict | None:
    """No acesso livre, quem chega sem sessão entra como o usuário de demonstração configurado."""
    if config.PRODUCAO or not config.ACESSO_LIVRE:
        return None
    u = db.q("SELECT usuario, nome, perfil FROM usuarios WHERE usuario=?", (config.USUARIO_LIVRE,), um=True)
    return dict(u) if u else None


def usuario_da_requisicao(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    usuario = (_ler(token) if token else None) or usuario_livre()
    if not usuario:
        return None
    # SEG.02: a permissão nunca vem do perfil gravado no cookie.
    # Uma mudança/revogação no banco vale imediatamente para todas as rotas.
    atual = db.q("SELECT usuario, nome, perfil, conta_id FROM usuarios WHERE usuario=?",
                 (usuario["usuario"],), um=True)
    if not atual or not atual["conta_id"] or (
        config.PRODUCAO and atual["conta_id"] == CONTA_DEMO
    ):
        return None
    return {**usuario, "nome": atual["nome"], "perfil": atual["perfil"],
            "conta_id": atual["conta_id"]}


def exigir(request: Request, perfil_minimo: str) -> dict:
    u = getattr(request.state, "usuario", None) or usuario_da_requisicao(request)
    if not u:
        raise AuthenticationError("Entre na sua conta para continuar.", code=ErrorCode.AUTH_REQUIRED)
    if not perfil_autorizado(u["perfil"], perfil_minimo):
        raise AuthorizationError(f"Só {NOMES[perfil_minimo].lower()} ou acima pode fazer isso.", code=ErrorCode.AUTH_FORBIDDEN)
    return u
