"""SEG.02b — vínculos individuais, isolamento e regressão multiempresa."""
import secrets

from fastapi.testclient import TestClient

from app import auth, config, db, seed
from app.main import app


def _empresa():
    conta = seed.criar_conta("ACL " + secrets.token_hex(5))
    ws1 = seed.criar_cliente("Cliente A " + secrets.token_hex(3), "", None, conta_id=conta)
    ws2 = seed.criar_cliente("Cliente B " + secrets.token_hex(3), "", None, conta_id=conta)
    return conta, ws1, ws2


def _novo(conta, perfil):
    login = "acl_" + secrets.token_hex(5)
    auth.criar_usuario(conta, login, "Pessoa ACL", "senha-acl-123", perfil)
    cliente = TestClient(app)
    assert cliente.post("/api/login", json={"usuario": login, "senha": "senha-acl-123"}).status_code == 200
    return cliente, login


def _atribuir(cliente, usuario, workspaces, restrito=True):
    return cliente.post("/api/usuarios/workspaces", json={
        "usuario": usuario, "restrito": restrito, "workspaces": workspaces,
    })


def test_restricao_por_workspace_apos_login_e_estado_filtrado(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws1, ws2 = _empresa()
    admin, _ = _novo(conta, "admin")
    operador, login = _novo(conta, "operador")
    with admin, operador:
        assert operador.get("/api/ws/" + ws2 + "/documentos").status_code == 200
        assert _atribuir(admin, login, [ws1]).status_code == 200
        estado = operador.get("/api/estado").json()
        assert {w["id"] for w in estado["clientes"]} == {ws1}
        assert operador.get("/api/ws/" + ws1 + "/documentos").status_code == 200
        assert operador.get("/api/ws/" + ws2 + "/documentos").status_code == 404
        assert operador.post("/api/ws/" + ws2 + "/envios", json={}).status_code == 404
        assert _atribuir(admin, login, [ws2]).status_code == 200
        assert operador.get("/api/ws/" + ws1 + "/documentos").status_code == 404
        assert operador.get("/api/ws/" + ws2 + "/documentos").status_code == 200


def test_recurso_por_id_exige_acl_nao_apenas_conta(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws1, ws2 = _empresa()
    eid = db.x("INSERT INTO envios(ws,nome,status) VALUES(?,?,'pausado')", (ws2, "Privado"))
    admin, _ = _novo(conta, "admin")
    revisor, login = _novo(conta, "revisor")
    with admin, revisor:
        assert revisor.get("/api/envios/" + str(eid)).status_code == 200
        assert _atribuir(admin, login, [ws1]).status_code == 200
        assert revisor.get("/api/envios/" + str(eid)).status_code == 404
        assert revisor.post("/api/envios/" + str(eid) + "/cancelar").status_code == 404


def test_politica_sem_vinculos_nega_tudo_e_reabrir_restaura(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws1, ws2 = _empresa()
    admin, _ = _novo(conta, "admin")
    operador, login = _novo(conta, "operador")
    with admin, operador:
        assert _atribuir(admin, login, []).status_code == 200
        assert operador.get("/api/estado").json()["clientes"] == []
        assert operador.get("/api/ws/" + ws1 + "/documentos").status_code == 404
        assert operador.get("/api/ws/" + ws2 + "/documentos").status_code == 404
        assert _atribuir(admin, login, [], False).status_code == 200
        assert {w["id"] for w in operador.get("/api/estado").json()["clientes"]} == {ws1, ws2}


def test_restrito_nao_gerencia_vinculos_e_admin_nao_se_bloqueia(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws1, _ = _empresa()
    admin, login_admin = _novo(conta, "admin")
    revisor, login = _novo(conta, "revisor")
    with admin, revisor:
        assert revisor.get("/api/usuarios/workspaces?usuario=" + login).status_code == 403
        assert _atribuir(revisor, login, [ws1]).status_code == 403
        assert _atribuir(admin, login_admin, [ws1]).status_code == 400
        assert admin.get("/api/ws/" + ws1 + "/documentos").status_code == 200


def test_admin_nao_pode_vincular_usuario_ou_workspace_de_outra_conta(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta_a, ws_a, _ = _empresa()
    conta_b, ws_b, _ = _empresa()
    admin, _ = _novo(conta_a, "admin")
    operador, login_a = _novo(conta_a, "operador")
    externo, login_b = _novo(conta_b, "operador")
    with admin, operador, externo:
        assert _atribuir(admin, login_b, [ws_a]).status_code == 404
        assert _atribuir(admin, login_a, [ws_b]).status_code == 404
        assert admin.get("/api/usuarios/workspaces?usuario=" + login_b).status_code == 404
        assert operador.get("/api/ws/" + ws_a + "/documentos").status_code == 200
        assert externo.get("/api/ws/" + ws_b + "/documentos").status_code == 200


def test_invalidos_nao_mudam_politica_anterior(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws1, ws2 = _empresa()
    admin, _ = _novo(conta, "admin")
    operador, login = _novo(conta, "operador")
    with admin, operador:
        assert _atribuir(admin, login, [ws1]).status_code == 200
        assert _atribuir(admin, login, [ws1, ws1]).status_code == 400
        politica = admin.get("/api/usuarios/workspaces?usuario=" + login).json()
        assert politica["restrito"] is True and politica["workspaces"] == [ws1]
        assert operador.get("/api/ws/" + ws2 + "/documentos").status_code == 404
