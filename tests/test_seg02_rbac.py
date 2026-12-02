"""SEG.02 — autorização por operação e isolamento entre workspaces."""
import secrets

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, seed
from app.api.permissoes import OPERACOES, operacao_autorizada
from app.main import app


def _conta_e_login(perfil):
    cid = seed.criar_conta(f"RBAC {secrets.token_hex(5)}")
    ws = seed.criar_cliente(f"Workspace {secrets.token_hex(4)}", "", None, conta_id=cid)
    login = f"rbac_{secrets.token_hex(5)}"
    auth.criar_usuario(cid, login, "Pessoa RBAC", "senha-rbac-123", perfil)
    return cid, ws, login


def _autenticado(login):
    cliente = TestClient(app)
    resposta = cliente.post("/api/login", json={"usuario": login, "senha": "senha-rbac-123"})
    assert resposta.status_code == 200
    return cliente


@pytest.mark.parametrize("perfil,operacao,permitido", [
    ("admin", "usuarios.criar", True),
    ("revisor", "usuarios.criar", False),
    ("operador", "usuarios.criar", False),
    ("admin", "documentos.decidir", True),
    ("revisor", "documentos.decidir", True),
    ("operador", "documentos.decidir", False),
    ("operador", "envios.criar", True),
    ("operador", "workspaces.configurar", False),
    ("perfil-desconhecido", "envios.criar", False),
    ("admin", "operacao.inexistente", False),
])
def test_matriz_explicita(perfil, operacao, permitido):
    assert operacao_autorizada(perfil, operacao) is permitido


def test_matriz_nao_aceita_operacoes_sem_autorizados():
    assert all(p and p <= {"admin", "revisor", "operador"} for p in OPERACOES.values())
    assert len(OPERACOES) == len(set(OPERACOES))


def test_downgrade_revoga_privilegio_de_cookie_antigo(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, ws, login = _conta_e_login("admin")
    with _autenticado(login) as cliente:
        cookie = cliente.cookies.get(auth.COOKIE)
        assert cliente.get("/api/usuarios").status_code == 200
        assert cliente.get("/api/ws/" + ws + "/documentos").status_code == 200
        db.x("UPDATE usuarios SET perfil='operador' WHERE usuario=?", (login,))
        # Mesmo cookie admin: a autorização é derivada do banco, não do token.
        assert cliente.cookies.get(auth.COOKIE) == cookie
        assert cliente.get("/api/usuarios").status_code == 403
        assert cliente.post("/api/ws/" + ws + "/reconciliar").status_code == 403
        assert cliente.get("/api/ws/" + ws + "/documentos").status_code == 200
        assert cliente.get("/api/estado").json()["usuario"]["perfil"] == "operador"


def test_promocao_exige_perfil_atual_e_nao_novo_login(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, _, login = _conta_e_login("operador")
    with _autenticado(login) as cliente:
        assert cliente.get("/api/usuarios").status_code == 403
        db.x("UPDATE usuarios SET perfil='admin' WHERE usuario=?", (login,))
        assert cliente.get("/api/usuarios").status_code == 200


def test_usuario_excluido_perde_todas_as_rotas(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, ws, login = _conta_e_login("admin")
    with _autenticado(login) as cliente:
        assert cliente.get("/api/ws/" + ws + "/documentos").status_code == 200
        db.x("DELETE FROM usuarios WHERE usuario=?", (login,))
        assert cliente.get("/api/usuarios").status_code == 401
        assert cliente.get("/api/ws/" + ws + "/documentos").status_code == 401
        assert cliente.get("/api/estado").json()["usuario"] is None


def test_revisor_nao_escalona_usuarios_e_operador_nao_concilia(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, ws, revisor = _conta_e_login("revisor")
    _, ws_operador, operador = _conta_e_login("operador")
    with _autenticado(revisor) as r, _autenticado(operador) as o:
        assert r.get("/api/usuarios").status_code == 403
        assert o.post("/api/ws/" + ws_operador + "/reconciliar").status_code == 403
        assert r.post("/api/ws/" + ws + "/reconciliar").status_code == 200


def test_admin_de_outra_empresa_nao_acessa_workspace(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, ws_vitima, _ = _conta_e_login("admin")
    _, _, login_atacante = _conta_e_login("admin")
    with _autenticado(login_atacante) as atacante:
        assert atacante.post("/api/ws/" + ws_vitima + "/reconciliar").status_code == 404
        assert atacante.get("/api/ws/" + ws_vitima + "/documentos").status_code == 404
