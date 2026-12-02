"""SEG.03 — Origin/Referer de ações autenticadas por cookie e cookies Secure."""
import secrets

from fastapi.testclient import TestClient

from app import auth, config, seed
from app.main import app


def _usuario_real():
    cid = seed.criar_conta(f"Empresa CSRF {secrets.token_hex(4)}")
    login = f"csrf_{secrets.token_hex(5)}"
    auth.criar_usuario(cid, login, "Pessoa Seg03", "senha-segura-123", "admin")
    return login


def _cliente_autenticado(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    seed.semear()
    login = _usuario_real()
    cliente = TestClient(app, base_url="https://testserver")
    resp = cliente.post("/api/login", json={"usuario": login, "senha": "senha-segura-123"})
    assert resp.status_code == 200
    monkeypatch.setattr(config, "PRODUCAO", True)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    monkeypatch.setattr(config, "ORIGENS_PERMITIDAS", frozenset({"https://testserver"}))
    return cliente


def test_seg03_bloqueia_origem_externa_sem_revogar_cookie(monkeypatch):
    cliente = _cliente_autenticado(monkeypatch)
    try:
        rejeitada = cliente.post("/api/sair", headers={"Origin": "https://site-malicioso.test"})
        assert rejeitada.status_code == 403
        assert rejeitada.json()["error_code"]
        assert cliente.get("/api/estado").json()["usuario"] is not None
        assert cliente.post("/api/sair", headers={"Origin": "https://testserver"}).status_code == 200
        assert cliente.get("/api/estado").json()["usuario"] is None
    finally:
        cliente.close()


def test_seg03_rejeita_ausencia_de_origem_e_aceita_referer(monkeypatch):
    cliente = _cliente_autenticado(monkeypatch)
    try:
        assert cliente.post("/api/sair").status_code == 403
        assert cliente.post("/api/sair", headers={"Referer": "https://testserver/painel"}).status_code == 200
    finally:
        cliente.close()


def test_seg03_rejeita_origin_null_e_host_parecido(monkeypatch):
    cliente = _cliente_autenticado(monkeypatch)
    try:
        assert cliente.post("/api/sair", headers={"Origin": "null"}).status_code == 403
        assert cliente.post("/api/sair", headers={"Origin": "https://testserver.evil.test"}).status_code == 403
    finally:
        cliente.close()


def test_seg03_cookie_secure_em_producao_e_login_local_permitido(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", True)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    login = _usuario_real()
    with TestClient(app, base_url="https://testserver") as cliente:
        r = cliente.post("/api/login", json={"usuario": login, "senha": "senha-segura-123"})
        assert r.status_code == 200
        cookie = r.headers.get("set-cookie", "").lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    monkeypatch.setattr(config, "PRODUCAO", False)
    with TestClient(app) as cliente:
        r = cliente.post("/api/login", json={"usuario": login, "senha": "senha-segura-123"})
        assert r.status_code == 200
        assert "secure" not in r.headers.get("set-cookie", "").lower()
