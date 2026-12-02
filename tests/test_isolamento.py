"""Separação entre empresas em todas as rotas com login. A lista vem da própria API: rota nova entra sozinha."""
import json
import re
import secrets
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import auth, db, originais, seed
from app.main import _DONO, PUBLICAS, SEM_RECURSO, app

ERP = "/api/erp/v1/"
FORMATOS = ["{}", "+{}", "-{}", " {}", "{} ", "0{}", "0_{}", "{}.0", "{}\n", "\t{}", "١{}", "{}\u0000", "{}" + "0" * 30]
METODOS = {"get", "post", "put", "patch", "delete"}


def _rotas():
    """(método, caminho) de toda rota da API que exige login, inclusive as incluídas de outros módulos."""
    return [(m, c) for c, ms in app.openapi()["paths"].items() if c.startswith("/api/")
            and c not in PUBLICAS and not c.startswith(ERP) for m in ms if m in METODOS]


ROTAS = _rotas()
COM_NUMERO = [(m, c) for m, c in ROTAS if "{" in c and not c.startswith("/api/ws/")]
COM_WS = [(m, c) for m, c in ROTAS if c.startswith("/api/ws/")]


def _empresa(nome):
    cid = seed.criar_conta(nome)
    ws = seed.criar_cliente(f"Cliente {nome}", "", None, conta_id=cid)
    login = f"iso{secrets.token_hex(5)}"
    auth.criar_usuario(cid, login, f"Pessoa {nome}", "senha-ficticia-1", "admin")
    return ws, login


def _entrar(login):
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/login", json={"usuario": login, "senha": "senha-ficticia-1"}).status_code == 200
    return c


@pytest.fixture(scope="module")
def vitima():
    """Um registro fictício de cada tipo, com uma marca para achar qualquer vazamento."""
    seed.semear()
    ws, login = _empresa("Vitima")
    marca, agora = f"MARCA{secrets.token_hex(6)}", db.agora()
    eid = db.x("INSERT INTO envios(ws, nome, status, total) VALUES(?,?,'pausado',1)", (ws, marca))
    pid = originais.inserir("paginas", {"envio_id": eid, "n": 1, "status": "feita"}, {"texto": marca}, {"texto": marca})
    did = originais.inserir("docs", {"envio_id": eid, "ws": ws, "tipo": marca, "conf": 50, "pag_ini": 1, "pag_fim": 1,
                                     "status": "revisao", "criado_em": agora}, {"pessoa": marca})
    nid = originais.inserir("notas", {"ws": ws, "numero": marca, "cnpj_prestador": "1", "status": "divergente",
                                      "envio_id": eid, "doc_id": did}, {"xml": f"<a>{marca}</a>"})
    div = db.x("""INSERT INTO divergencias(ws, nota_id, regra, severidade, mensagem, status, criado_em)
                  VALUES(?,?,'SEM_CONTRATO','critica',?,'aberta',?)""", (ws, nid, marca, agora))
    dados = json.dumps({"campos": {"numero": marca}})
    fid = originais.inserir("documentos_fiscais", {"ws": ws, "envio_id": eid, "sha256": marca, "modelo": "55",
                                                   "tipo": "nfe", "criado_em": agora}, {"dados": dados}, {"dados": dados})
    iid = db.x("""INSERT INTO integracoes(nome, ws, token_hash, token_prefix, criada_em) VALUES(?,?,?,'prefixo',?)""",
               (marca, ws, secrets.token_hex(32), agora))
    wid = db.x("""INSERT INTO webhook_destinos
                  (ws,nome,url,eventos,segredo_nonce,segredo_cifrado,ativo,criado_em,atualizado_em)
                  VALUES(?,?,?,?,?,?,1,?,?)""",
               (ws, marca, "https://webhook.invalid/", "[]", "", "segredo-ficticio", agora, agora))
    return {"ws": ws, "login": login, "marca": marca, "ids": {
        "envios": eid, "paginas": pid, "docs": did, "notas": nid, "divergencias": div, "documentos-fiscais": fid,
        "integracoes": iid, "webhooks": wid}}


@pytest.fixture(scope="module")
def fora():
    return _entrar(_empresa("Atacante")[1])


TABELAS = ("workspaces", "envios", "paginas", "docs", "notas", "divergencias", "documentos_fiscais", "integracoes",
           "integracao_eventos", "integracao_requisicoes", "webhook_destinos", "webhook_entregas", "acessos", "avisos", "trilha", "config", "tipos",
           "fornecedores", "contratos", "aditivos", "eventos", "arquivos", "exemplos", "busca")


def _foto():
    return {t: sorted(json.dumps(r, default=str, sort_keys=True) for r in db.q(f"SELECT * FROM {t}")) for t in TABELAS}


def _pedir(c, metodo, caminho):
    corpo = {} if metodo in ("get", "delete") else {"json": {
        "motivo": "Teste de acesso", "acao": "reabrir", "comentario": "teste", "nome": "Intruso", "limiar": 41}}
    return c.request(metodo.upper(), caminho, **corpo)


def _trocar(caminho, valor):
    """Coloca o valor no primeiro parâmetro (o recurso) e "x" nos demais."""
    return re.sub(r"\{[^}]+\}", "x", re.sub(r"\{[^}]+\}", lambda m: quote(str(valor), safe=""), caminho, count=1))


def test_toda_rota_esta_em_uma_das_listas():
    """Rota nova sem dono definido quebra este teste (e responde 404 até entrar na lista)."""
    assert len(ROTAS) >= 45 and any(c.startswith("/api/integracoes/{") for _, c in ROTAS)
    for _, c in ROTAS:
        if "{" not in c:
            assert c in SEM_RECURSO, c
        elif not c.startswith("/api/ws/{"):
            assert re.match(r"/api/([a-z-]+)/\{", c)[1] in _DONO, c
    assert {re.match(r"/api/([a-z-]+)/", c)[1] for _, c in COM_NUMERO} == set(_DONO)


@pytest.mark.parametrize("metodo,caminho", COM_NUMERO)
def test_outra_empresa_nao_alcanca_nenhum_registro(vitima, fora, metodo, caminho):
    antes, recurso = _foto(), caminho.split("/")[2]
    for formato in FORMATOS:
        r = _pedir(fora, metodo, _trocar(caminho, formato.format(vitima["ids"][recurso])))
        assert r.status_code in (404, 405, 422), (formato, r.status_code, r.text[:200])
        assert vitima["marca"] not in r.text
    assert _foto() == antes  # nada foi lido, criado, alterado ou apagado


@pytest.mark.parametrize("metodo,caminho", COM_WS)
def test_outra_empresa_nao_alcanca_o_workspace(vitima, fora, metodo, caminho):
    antes, ws = _foto(), vitima["ws"]
    for valor in (ws, ws.upper(), f" {ws}", f"{ws} ", f"{ws}\n", f"./{ws}", f"x/../{ws}"):
        r = _pedir(fora, metodo, _trocar(caminho, valor))
        assert r.status_code in (404, 405, 422), (valor, r.status_code, r.text[:200])
        assert vitima["marca"] not in r.text
    assert _foto() == antes


@pytest.mark.parametrize("metodo,caminho", ROTAS)
def test_sem_login_nada_responde(vitima, metodo, caminho):
    c = TestClient(app, raise_server_exceptions=False)
    recurso = caminho.split("/")[2]
    for valor in (vitima["ids"].get(recurso, vitima["ws"]), f"+{vitima['ids'].get(recurso, 1)}"):
        assert _pedir(c, metodo, _trocar(caminho, valor)).status_code == 401


@pytest.mark.parametrize("caminho", sorted(SEM_RECURSO - {"/api/usuarios/workspaces"}))
def test_listas_gerais_so_trazem_a_propria_empresa(vitima, fora, caminho):
    r = fora.get(caminho)
    assert r.status_code in (200, 404, 405)
    assert vitima["marca"] not in r.text and vitima["login"] not in r.text and vitima["ws"] not in r.text


def test_consulta_politica_workspace_nao_revela_usuario_de_outra_empresa(vitima, fora):
    """Consulta válida deve chegar à ACL: 404, não 422 por falta de parâmetro."""
    r = fora.get("/api/usuarios/workspaces", params={"usuario": vitima["login"]})
    assert r.status_code == 404, r.text
    assert vitima["marca"] not in r.text and vitima["login"] not in r.text and vitima["ws"] not in r.text


def test_consulta_politica_workspace_sem_usuario_e_rejeitada(fora):
    """Sem parâmetro obrigatório, a validação HTTP responde 422."""
    assert fora.get("/api/usuarios/workspaces").status_code == 422


def test_integracao_nao_pode_ser_criada_no_workspace_de_outra_empresa(vitima, fora):
    antes = _foto()
    r = fora.post("/api/integracoes", json={"nome": "Intrusa", "ws": vitima["ws"], "permissoes": ["results:read"]})
    assert r.status_code == 404
    assert _foto() == antes


def test_a_propria_empresa_continua_acessando(vitima):
    dona, ids = _entrar(vitima["login"]), vitima["ids"]
    for caminho in (f"/api/ws/{vitima['ws']}/documentos", f"/api/ws/{vitima['ws']}/resumo", f"/api/envios/{ids['envios']}",
                    f"/api/docs/{ids['docs']}", f"/api/notas/{ids['notas']}", f"/api/integracoes/{ids['integracoes']}",
                    f"/api/documentos-fiscais/{ids['documentos-fiscais']}", f"/api/integracoes/{ids['integracoes']}/requisicoes",
                    "/api/usuarios", "/api/integracoes"):
        assert dona.get(caminho).status_code == 200, caminho
    assert vitima["marca"] in dona.get(f"/api/envios/{ids['envios']}").text
    assert dona.post(f"/api/notas/{ids['notas']}/xml", json={"motivo": "Conferir a nota"}).status_code == 200


def test_registro_inexistente_e_de_outra_empresa_respondem_igual(vitima, fora):
    for recurso, rid in vitima["ids"].items():
        metodo, caminho = next((m, c) for m, c in COM_NUMERO if c.startswith(f"/api/{recurso}/"))
        outra, nenhum = (_pedir(fora, metodo, _trocar(caminho, v)) for v in (rid, 999_999_999))
        assert (outra.status_code, outra.text) == (nenhum.status_code, nenhum.text) and outra.status_code == 404


def test_caminho_novo_e_negado_ate_ter_dono(fora):
    for caminho in ("/api/recurso-novo", "/api/recurso-novo/1", "/api/usuarios/1", "/api/ws", "/api/ws/", "/api/docs"):
        assert fora.get(caminho).status_code == 404, caminho


@pytest.mark.parametrize("host", ["x/api/login?", "x/api/erp/v1/y?", "x/api/usuarios?"])
def test_cabecalho_host_nao_muda_a_conferencia(vitima, fora, host):
    url = f"/api/docs/{vitima['ids']['docs']}"
    assert TestClient(app).get(url, headers={"host": host}).status_code in (400, 401)
    assert fora.get(url, headers={"host": host}).status_code in (400, 404)
