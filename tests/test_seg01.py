"""SEG.01 — credenciais demonstrativas são exclusivas de teste e desenvolvimento."""
import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, seed
from app.core.errors import AuthenticationError, DomainValidationError
from app.main import app


def test_desenvolvimento_preserva_login_demonstrativo(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    seed.semear()
    auth.criar_usuarios_padrao()
    assert auth.entrar("admin", "admin123")[1]["usuario"] == "admin"


def test_producao_nao_autentica_demo_mas_preserva_empresa_real(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    seed.semear()
    auth.criar_usuarios_padrao()
    token_antigo, _ = auth.entrar("admin", "admin123")
    cid = seed.criar_conta("Empresa Teste Seg01")
    usuario = "seg01_empresareal"
    if not db.q("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)):
        auth.criar_usuario(cid, usuario, "Pessoa Seg01", "senha-segura-123", "admin")
    monkeypatch.setattr(config, "PRODUCAO", True)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    with pytest.raises(AuthenticationError):
        auth.entrar("admin", "admin123")
    assert auth.entrar(usuario, "senha-segura-123")[1]["usuario"] == usuario
    with TestClient(app) as cliente:
        cliente.cookies.set(auth.COOKIE, token_antigo)
        r = cliente.get("/api/estado")
        assert r.status_code == 200 and r.json()["usuario"] is None
        assert cliente.get("/api/ws/horizonte/resumo").status_code == 401


def test_producao_nao_recria_nem_troca_senhas_demo(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    seed.semear()
    auth.criar_usuarios_padrao()
    antes = {u: db.q("SELECT senha_hash FROM usuarios WHERE usuario=?", (u,), um=True)["senha_hash"]
             for u in ("admin", "operador", "revisor")}
    monkeypatch.setattr(config, "PRODUCAO", True)
    auth.criar_usuarios_padrao()
    depois = {u: db.q("SELECT senha_hash FROM usuarios WHERE usuario=?", (u,), um=True)["senha_hash"]
              for u in antes}
    assert depois == antes


def test_producao_rejeita_acesso_livre(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", True)
    monkeypatch.setattr(config, "ACESSO_LIVRE", True)
    assert auth.usuario_livre() is None
    with pytest.raises(RuntimeError, match="CONCILIA_ACESSO_LIVRE"):
        with TestClient(app):
            pass


def test_producao_rejeita_senha_padrao_em_conta_real(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    cid = seed.criar_conta("Empresa Teste Seg01 Senha")
    auth.criar_usuario(cid, "seg01_senhalegada", "Usuario Legado", "admin123", "operador")
    monkeypatch.setattr(config, "PRODUCAO", True)
    with pytest.raises(AuthenticationError):
        auth.entrar("seg01_senhalegada", "admin123")
    with pytest.raises(DomainValidationError, match="senha demonstrativa"):
        auth.validar_usuario("seg01_novo", "Novo Usuario", "operador123")
