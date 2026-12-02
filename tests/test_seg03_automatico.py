"""SEG.03b — renovação automática e limite absoluto controlado pelo backend."""
import secrets
from fastapi.testclient import TestClient
from app import auth, config, seed
from app.main import app


def usuario():
    conta = seed.criar_conta(f"Tempo {secrets.token_hex(5)}")
    login = f"tempo_{secrets.token_hex(5)}"
    auth.criar_usuario(conta, login, "Teste Sessao", "senha-teste-123", "operador")
    return login


def test_10_horas_e_limite_absoluto_24_horas(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    relogio = [1_800_000_000.0]
    monkeypatch.setattr(auth, "_agora_sessao", lambda: relogio[0])
    login = usuario()
    with TestClient(app) as c:
        r = c.post("/api/login", json={"usuario": login, "senha": "senha-teste-123"})
        assert r.status_code == 200
        inicial = relogio[0]
        assert c.get("/api/sessao/status").json() == {
            "expira_em": inicial + 12 * 3600,
            "renovar_em": inicial + 10 * 3600,
            "limite_absoluto_em": inicial + 24 * 3600,
        }
        relogio[0] = inicial + 10 * 3600
        assert c.post("/api/sessao/renovar").status_code == 200
        info = c.get("/api/sessao/status").json()
        assert info["expira_em"] == inicial + 22 * 3600
        assert info["limite_absoluto_em"] == inicial + 24 * 3600
        relogio[0] = inicial + 20 * 3600
        assert c.post("/api/sessao/renovar").status_code == 200
        assert c.get("/api/sessao/status").json()["expira_em"] == inicial + 24 * 3600
        relogio[0] = inicial + 24 * 3600
        assert c.get("/api/sessao/status").status_code == 401
        assert c.post("/api/sessao/renovar").status_code == 401
        assert c.get("/api/estado").json()["usuario"] is None


def test_legado_preserva_inicio_original(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    relogio = [1_800_000_000.0]
    monkeypatch.setattr(auth, "_agora_sessao", lambda: relogio[0])
    login = usuario()
    inicio = relogio[0]
    token = auth._assinar({
        "usuario": login, "nome": "Teste Sessao", "perfil": "operador",
        "exp": inicio + 12 * 3600, "sid": secrets.token_hex(16),
        "sv": auth._versao_sessao(login),
    })
    with TestClient(app) as c:
        c.cookies.set(auth.COOKIE, token)
        relogio[0] += 10 * 3600
        assert c.post("/api/sessao/renovar").status_code == 200
        assert c.get("/api/sessao/status").json()["limite_absoluto_em"] == inicio + 24 * 3600


def test_expiracao_e_revogacao_impedem_renovacao(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    relogio = [1_800_000_000.0]
    monkeypatch.setattr(auth, "_agora_sessao", lambda: relogio[0])
    login = usuario()
    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": login, "senha": "senha-teste-123"}).status_code == 200
        relogio[0] += 12 * 3600
        assert c.post("/api/sessao/renovar").status_code == 401
        relogio[0] -= 10 * 3600
        assert c.post("/api/sessao/encerrar-todas").status_code == 200
        assert c.get("/api/sessao/status").status_code == 401


def test_status_exige_cookie_real(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", True)
    with TestClient(app) as c:
        assert c.get("/api/sessao/status").status_code == 401
