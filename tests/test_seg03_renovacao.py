"""SEG.03b — rotação de SID e revogação de sessão anterior."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import auth, config, seed
from app.core.errors import AuthenticationError
from app.main import app


def _conta():
    cid = seed.criar_conta(f"Empresa Renovacao {secrets.token_hex(4)}")
    login = f"renew_{secrets.token_hex(6)}"
    auth.criar_usuario(cid, login, "Pessoa Renovacao", "senha-segura-123", "admin")
    return login


def test_renovar_invalida_cookie_antigo_e_preserva_sessao_nova(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    usuario = _conta()
    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": usuario, "senha": "senha-segura-123"}).status_code == 200
        antigo = c.cookies.get(auth.COOKIE)
        resp = c.post("/api/sessao/renovar")
        assert resp.status_code == 200, resp.text
        novo = c.cookies.get(auth.COOKIE)
        assert novo and novo != antigo
        assert c.get("/api/estado").json()["usuario"]["usuario"] == usuario

        with TestClient(app) as atacante:
            atacante.cookies.set(auth.COOKIE, antigo)
            assert atacante.get("/api/estado").json()["usuario"] is None
            assert atacante.post("/api/sessao/renovar").status_code == 401

        assert c.post("/api/sair").status_code == 200
        assert c.get("/api/estado").json()["usuario"] is None


def test_duas_renovacoes_do_mesmo_cookie_apenas_uma_passa(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    login = _conta()
    token, _ = auth.entrar(login, "senha-segura-123")
    barreira = threading.Barrier(2)

    class RequestFake:
        cookies = {auth.COOKIE: token}

    def renovar(_):
        barreira.wait(timeout=5)
        try:
            return auth.renovar_sessao(RequestFake())
        except AuthenticationError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(renovar, range(2)))
    assert sum(valor is not None for valor in resultados) == 1
    assert auth._ler(token) is None
    assert auth._ler(next(x for x in resultados if x)) is not None


def test_renovacao_em_producao_respeita_origem_e_cookie_secure(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", True)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    monkeypatch.setattr(config, "ORIGENS_PERMITIDAS", frozenset({"https://testserver"}))
    login = _conta()
    with TestClient(app, base_url="https://testserver") as c:
        assert c.post("/api/login", json={"usuario": login, "senha": "senha-segura-123"}).status_code == 200
        assert c.post("/api/sessao/renovar", headers={"Origin": "https://site-invalido.test"}).status_code == 403
        resp = c.post("/api/sessao/renovar", headers={"Origin": "https://testserver"})
        assert resp.status_code == 200, resp.text
        cookie = resp.headers.get("set-cookie", "").lower()
        assert "secure" in cookie and "httponly" in cookie


def test_renovacao_nao_aceita_token_ausente(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    with TestClient(app) as c:
        c.cookies.clear()
        assert c.post("/api/sessao/renovar").status_code == 401
