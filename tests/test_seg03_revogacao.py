"""SEG.03b — revogação global de sessões por usuário."""
import secrets

from fastapi.testclient import TestClient

from app import auth, config, seed
from app.main import app


def _usuario(conta=None):
    conta = conta or seed.criar_conta(f"Empresa {secrets.token_hex(5)}")
    login = f"revoga_{secrets.token_hex(5)}"
    auth.criar_usuario(conta, login, "Pessoa Revogacao", "senha-segura-123", "operador")
    return login


def _entrar(cliente, usuario, cabecalhos=None):
    resultado = cliente.post("/api/login", json={"usuario": usuario, "senha": "senha-segura-123"},
                             headers=cabecalhos)
    assert resultado.status_code == 200, resultado.text
    return cliente.cookies.get(auth.COOKIE)


def test_encerrar_todas_invalida_dispositivos_e_permite_novo_login(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    usuario = _usuario()
    with TestClient(app) as principal, TestClient(app) as secundario, TestClient(app) as antigo:
        sid1 = _entrar(principal, usuario)
        sid2 = _entrar(secundario, usuario)
        assert sid1 != sid2
        resp = principal.post("/api/sessao/encerrar-todas")
        assert resp.status_code == 200, resp.text
        assert principal.cookies.get(auth.COOKIE) is None
        assert principal.get("/api/estado").json()["usuario"] is None
        assert secundario.get("/api/estado").json()["usuario"] is None
        assert secundario.post("/api/sessao/renovar").status_code == 401
        antigo.cookies.set(auth.COOKIE, sid1)
        assert antigo.get("/api/estado").json()["usuario"] is None
        assert antigo.post("/api/sessao/renovar").status_code == 401
        novo = _entrar(principal, usuario)
        assert novo not in (sid1, sid2)
        assert principal.get("/api/estado").json()["usuario"]["usuario"] == usuario


def test_revogacao_nao_afeta_outros_usuarios_e_outra_conta(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta = seed.criar_conta(f"Empresa {secrets.token_hex(5)}")
    usuario = _usuario(conta)
    colega = _usuario(conta)
    externo = _usuario()
    with TestClient(app) as principal, TestClient(app) as colega_cliente, TestClient(app) as externo_cliente:
        _entrar(principal, usuario)
        _entrar(colega_cliente, colega)
        _entrar(externo_cliente, externo)
        assert principal.post("/api/sessao/encerrar-todas").status_code == 200
        assert colega_cliente.get("/api/estado").json()["usuario"]["usuario"] == colega
        assert externo_cliente.get("/api/estado").json()["usuario"]["usuario"] == externo


def test_anonimo_nao_pode_revogar_sessoes(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    with TestClient(app) as cliente:
        assert cliente.post("/api/sessao/encerrar-todas").status_code == 401


def test_revogacao_respeita_protecao_de_origem_em_producao(monkeypatch):
    monkeypatch.setattr(config, "PRODUCAO", False)
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    usuario = _usuario()
    with TestClient(app, base_url="https://testserver") as cliente:
        token = _entrar(cliente, usuario)
        monkeypatch.setattr(config, "PRODUCAO", True)
        monkeypatch.setattr(config, "ORIGENS_PERMITIDAS", frozenset({"https://testserver"}))
        assert cliente.post("/api/sessao/encerrar-todas",
                            headers={"Origin": "https://externo.test"}).status_code == 403
        assert cliente.get("/api/estado").json()["usuario"]["usuario"] == usuario
        assert cliente.post("/api/sessao/encerrar-todas",
                            headers={"Origin": "https://testserver"}).status_code == 200
        with TestClient(app, base_url="https://testserver") as antigo:
            antigo.cookies.set(auth.COOKIE, token)
            assert antigo.get("/api/estado").json()["usuario"] is None
