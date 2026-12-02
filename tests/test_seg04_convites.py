"""SEG.04 — convites de uso único, expiração e privilégio administrativo."""
from concurrent.futures import ThreadPoolExecutor
import secrets

import pytest
from fastapi.testclient import TestClient
from app import auth, config, db, seed
from app.main import app
from app.services import convites_service


@pytest.fixture(autouse=True)
def ambiente_isolado(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    monkeypatch.setattr(config, "PRODUCAO", False)
    # Cada cenário testa sua própria quota, sem herdar requisições de testes anteriores.
    db.alterar("DELETE FROM api_rate_limits WHERE chave LIKE 'ativar_convite:%' OR chave LIKE 'alterar_perfil:%'")


def preparar():
    conta = seed.criar_conta("Convites " + secrets.token_hex(4))
    ws = seed.criar_cliente("Cliente " + secrets.token_hex(4), "", None, conta_id=conta)
    login = "adminconv_" + secrets.token_hex(5)
    auth.criar_usuario(conta, login, "Admin Convites", "senha-forte-admin", "admin")
    cliente = TestClient(app)
    assert cliente.post("/api/login", json={"usuario": login, "senha": "senha-forte-admin"}).status_code == 200
    return conta, ws, login, cliente


def convite(admin, ws=None, usuario=None, **opcoes):
    dados = {
        "usuario": usuario or "conv_" + secrets.token_hex(5),
        "nome": "Pessoa convidada",
        "perfil": "operador",
        "workspaces": [ws] if ws else [],
        "restrito": True,
    }
    dados.update(opcoes)
    return admin.post("/api/convites/criar", json=dados)


def test_convite_ativa_apenas_uma_vez_e_isola_ws(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    conta, ws, _, admin = preparar()
    outro_ws = seed.criar_cliente("Restrito", "", None, conta_id=conta)
    with admin:
        criado = convite(admin, ws)
        assert criado.status_code == 200, criado.text
        token = criado.json()["token"]
        assert len(token) > 30
        assert token not in str(db.q("SELECT * FROM convites_usuarios"))
        assert admin.get("/api/convites").status_code == 200
        with TestClient(app) as anonimo:
            metadados = anonimo.post("/api/convites/validar", json={"token": token})
            assert metadados.status_code == 200
            assert "token" not in metadados.json()
            ativar = anonimo.post("/api/convites/ativar", json={
                "token": token, "senha": "minha-senha-segura-123"
            })
            assert ativar.status_code == 200, ativar.text
            assert anonimo.post("/api/convites/ativar", json={
                "token": token, "senha": "minha-senha-segura-123"
            }).status_code == 400
            assert anonimo.post("/api/convites/validar", json={"token": token}).status_code == 400
            usuario = criado.json()["usuario"]
            assert anonimo.post("/api/login", json={
                "usuario": usuario, "senha": "minha-senha-segura-123"
            }).status_code == 200
            assert {w["id"] for w in anonimo.get("/api/estado").json()["clientes"]} == {ws}
            assert anonimo.get("/api/ws/" + outro_ws + "/documentos").status_code == 404


def test_convite_expirado_e_revogado(monkeypatch):
    monkeypatch.setattr(config, "ACESSO_LIVRE", False)
    _, ws, _, admin = preparar()
    with admin:
        primeiro = convite(admin, ws).json()
        db.alterar("UPDATE convites_usuarios SET expira_em=0 WHERE token_hash=?",
                   (convites_service._hash(primeiro["token"]),))
        with TestClient(app) as anonimo:
            assert anonimo.post("/api/convites/ativar", json={
                "token": primeiro["token"], "senha": "senha-segura-1234"
            }).status_code == 400
        segundo = convite(admin, ws).json()
        assert admin.post("/api/convites/revogar", json={
            "usuario": segundo["usuario"]
        }).status_code == 200
        with TestClient(app) as anonimo:
            assert anonimo.post("/api/convites/ativar", json={
                "token": segundo["token"], "senha": "senha-segura-1234"
            }).status_code == 400


def test_novo_convite_invalida_anterior_do_mesmo_usuario():
    _, ws, _, admin = preparar()
    with admin:
        login = "conv_" + secrets.token_hex(5)
        anterior = convite(admin, ws, login).json()
        novo = convite(admin, ws, login).json()
        with TestClient(app) as c:
            assert c.post("/api/convites/ativar", json={
                "token": anterior["token"], "senha": "senha-segura-1234"
            }).status_code == 400
            assert c.post("/api/convites/ativar", json={
                "token": novo["token"], "senha": "senha-segura-1234"
            }).status_code == 200


def test_convite_admin_e_workspace_externo_negados():
    _, ws, _, admin = preparar()
    _, outro_ws, _, outro_admin = preparar()
    with admin, outro_admin:
        assert convite(admin, ws, perfil="admin").status_code == 400
        assert convite(admin, outro_ws).status_code == 404
        with TestClient(app) as anonimo:
            assert anonimo.post("/api/convites/criar", json={
                "usuario": "x", "nome": "X",
            }).status_code == 401


def test_ativacao_concorrente_um_vencedor():
    _, ws, _, admin = preparar()
    with admin:
        criado = convite(admin, ws).json()
    def ativar(_):
        with TestClient(app) as c:
            return c.post("/api/convites/ativar", json={
                "token": criado["token"], "senha": "senha-segura-1234"
            }).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        resultado = list(pool.map(ativar, [0, 1]))
    assert sorted(resultado) == [200, 400]


def test_mudanca_de_perfil_exige_senha_revoga_sessoes():
    conta, ws, login_admin, admin = preparar()
    alvo = "alvoconv_" + secrets.token_hex(5)
    auth.criar_usuario(conta, alvo, "Pessoa Alvo", "senha-segura-1234", "operador")
    with admin, TestClient(app) as antigo:
        assert antigo.post("/api/login", json={
            "usuario": alvo, "senha": "senha-segura-1234"
        }).status_code == 200
        assert admin.post("/api/usuarios/perfil", json={
            "usuario": alvo, "perfil": "admin", "senha_admin": "errada"
        }).status_code == 401
        assert db.q("SELECT perfil FROM usuarios WHERE usuario=?", (alvo,), um=True)["perfil"] == "operador"
        assert admin.post("/api/usuarios/perfil", json={
            "usuario": alvo, "perfil": "admin", "senha_admin": "senha-forte-admin"
        }).status_code == 200
        assert antigo.get("/api/estado").json()["usuario"] is None
        assert antigo.get("/api/usuarios").status_code == 401
        assert admin.post("/api/usuarios/perfil", json={
            "usuario": login_admin, "perfil": "operador", "senha_admin": "senha-forte-admin"
        }).status_code == 400


def test_outra_conta_nao_altera_perfil_ou_revoga_convite():
    conta, ws, _, admin = preparar()
    conta2, _, _, externo = preparar()
    usuario = "outro_" + secrets.token_hex(5)
    auth.criar_usuario(conta2, usuario, "Externo", "senha-segura-1234", "operador")
    with admin, externo:
        assert admin.post("/api/usuarios/perfil", json={
            "usuario": usuario, "perfil": "admin", "senha_admin": "senha-forte-admin"
        }).status_code == 404
        convite_outro = convite(externo).json()
        assert admin.post("/api/convites/revogar", json={
            "usuario": convite_outro["usuario"]
        }).status_code == 404


def test_cadastro_direto_bloqueado_em_producao(monkeypatch):
    _, _, _, admin = preparar()
    with admin:
        monkeypatch.setattr(config, "PRODUCAO", True)
        monkeypatch.setattr(config, "ORIGENS_PERMITIDAS", frozenset({"https://testserver"}))
        # Produção usa confirmação de origem; credencial deve existir antes da troca.
        r = admin.post("/api/usuarios", headers={"Origin": "https://testserver"}, json={
            "nome": "Novo Direto", "usuario": "direto_" + secrets.token_hex(5),
            "senha": "senha-segura-1234", "perfil": "operador",
        })
        assert r.status_code == 403


def test_auditoria_registra_ciclo_sem_tokens_ou_senhas():
    conta, ws, _, admin = preparar()
    with admin:
        novo = convite(admin, ws).json()
        token = novo["token"]
        with TestClient(app) as ativador:
            assert ativador.post("/api/convites/ativar", json={
                "token": token, "senha": "senha-segura-1234"
            }).status_code == 200
        assert admin.post("/api/usuarios/perfil", json={
            "usuario": novo["usuario"], "perfil": "revisor",
            "senha_admin": "senha-forte-admin"
        }).status_code == 200
        eventos = db.q("SELECT * FROM auditoria_seguranca WHERE conta_id=?", (conta,))
        assert {e["acao"] for e in eventos} >= {
            "convite.criado", "convite.ativado", "perfil.alterado"
        }
        assert "revisor" in {e["perfil_novo"] for e in eventos}
        assert token not in str(eventos)
        assert "senha-segura-1234" not in str(eventos)
        assert "senha-forte-admin" not in str(eventos)
