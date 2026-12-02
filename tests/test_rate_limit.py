from types import SimpleNamespace

from app import db
from app.api import rate_limit


def _request(path="/api/login", ip="203.0.113.10"):
    return SimpleNamespace(
        scope={"path": path},
        client=SimpleNamespace(host=ip),
    )


def setup_function():
    db.x("DELETE FROM api_rate_limits")
    rate_limit._ultima_limpeza = 0


def test_login_bloqueia_depois_do_limite_na_janela(monkeypatch):
    monkeypatch.setattr(rate_limit.time, "time", lambda: 1_800_000_000)

    for _ in range(rate_limit.LIMITES["login"]):
        assert rate_limit.consumir_limite(_request()) is None

    espera = rate_limit.consumir_limite(_request())
    assert espera is not None
    assert 1 <= espera <= rate_limit.JANELA_SEGUNDOS


def test_erp_tem_limite_independente_da_api_geral(monkeypatch):
    monkeypatch.setattr(rate_limit.time, "time", lambda: 1_800_000_000)

    for _ in range(rate_limit.LIMITES["erp"]):
        assert rate_limit.consumir_limite(_request("/api/erp/v1/documents")) is None

    assert rate_limit.consumir_limite(_request("/api/erp/v1/documents")) is not None
    # O limite ERP não consome a cota geral da mesma origem.
    assert rate_limit.consumir_limite(_request("/api/documentos")) is None


def test_contadores_sao_separados_por_ip_e_janela(monkeypatch):
    instante = [1_800_000_000]
    monkeypatch.setattr(rate_limit.time, "time", lambda: instante[0])

    for _ in range(rate_limit.LIMITES["login"]):
        assert rate_limit.consumir_limite(_request()) is None
    assert rate_limit.consumir_limite(_request()) is not None

    assert rate_limit.consumir_limite(_request(ip="203.0.113.11")) is None

    instante[0] += rate_limit.JANELA_SEGUNDOS
    assert rate_limit.consumir_limite(_request()) is None


def test_middleware_retorna_429_antes_do_isolamento_apos_limite(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app

    db.x("DELETE FROM api_rate_limits")
    rate_limit._ultima_limpeza = 0
    monkeypatch.setattr(rate_limit.time, "time", lambda: 1_800_000_000)

    with TestClient(create_app()) as client:
        for _ in range(rate_limit.LIMITES["api"]):
            resposta = client.get("/api/rota-inexistente")
            assert resposta.status_code == 401
        bloqueada = client.get("/api/rota-inexistente")

    assert bloqueada.status_code == 429
    assert int(bloqueada.headers["Retry-After"]) > 0
    assert bloqueada.json()["error_code"] == "AUTH_RATE_LIMITED"
