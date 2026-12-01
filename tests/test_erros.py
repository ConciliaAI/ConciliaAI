"""Testes da hierarquia de exceções de domínio, ErrorCode e handlers globais (ARQ. 04)."""
import ast
import secrets
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth, cofre, conciliacao, db, ia, originais, protecao_ia, seed
from app.api.error_handlers import register_error_handlers
from app.cofre import ErroCofre
from app.core.errors import (
    AuthenticationError,
    AuthorizationError,
    ConciliaError,
    DomainValidationError,
    ErrorCode,
    ExternalServiceError,
    InfrastructureError,
    RateLimitError,
    ResourceNotFoundError,
)
from app.fiscal_xml_comum import XMLFiscalErro
from app.ia import SemIA
from app.integrations.auth import validar_token_integracao, verificar_escopo_integracao
from app.integrations.erp import _sanitizar_envio
from app.integrations.security import gerar_token, hash_token
from app.main import app
from app.protecao_ia import FalhaProtecao


def test_hierarquia_e_retrocompatibilidade_isinstance():
    xml_err = XMLFiscalErro("XML inválido")
    assert isinstance(xml_err, DomainValidationError)
    assert isinstance(xml_err, ConciliaError)
    assert isinstance(xml_err, ValueError)
    assert xml_err.code == ErrorCode.FISCAL_XML_INVALID
    assert xml_err.status_code == 400

    prot_err = FalhaProtecao("dados pessoais detectados")
    assert isinstance(prot_err, ConciliaError)
    assert isinstance(prot_err, RuntimeError)
    assert prot_err.code == ErrorCode.PROTECTION_FAILED
    assert prot_err.status_code == 422

    cofre_err = ErroCofre("chave errada")
    assert isinstance(cofre_err, InfrastructureError)
    assert isinstance(cofre_err, ConciliaError)
    assert isinstance(cofre_err, RuntimeError)
    assert cofre_err.code == ErrorCode.VAULT_ERROR
    assert cofre_err.status_code == 500

    ia_err = SemIA("sem cota")
    assert isinstance(ia_err, ExternalServiceError)
    assert isinstance(ia_err, ConciliaError)
    assert isinstance(ia_err, RuntimeError)
    assert ia_err.code == ErrorCode.AI_UNAVAILABLE
    assert ia_err.status_code == 503

    not_found = ResourceNotFoundError("Divergência não encontrada")
    assert isinstance(not_found, ConciliaError)
    assert isinstance(not_found, LookupError)
    assert not_found.code == ErrorCode.NOT_FOUND
    assert not_found.status_code == 404


def test_auth_e_conciliacao_nao_importam_http_exception():
    raiz = Path(__file__).resolve().parent.parent / "app"
    for caminho in (raiz / "auth.py", raiz / "conciliacao.py"):
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.ImportFrom):
                assert all(alias.name != "HTTPException" for alias in no.names), str(caminho)
            elif isinstance(no, ast.Import):
                assert all(alias.name != "fastapi" for alias in no.names), str(caminho)


def test_envelope_de_erro_e_request_id_nos_status_http():
    seed.semear()
    cid = seed.criar_conta(f"Empresa Erros {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cliente Erros", conta_id=cid)
    login_op = f"op_err_{secrets.token_hex(4)}"
    login_rev = f"rev_err_{secrets.token_hex(4)}"
    auth.criar_usuario(cid, login_op, "Operador Erros", "senha-segura-1", "operador")
    auth.criar_usuario(cid, login_rev, "Revisor Erros", "senha-segura-1", "revisor")

    with TestClient(app) as c:
        # 401 sem sessão
        r401 = c.get(f"/api/ws/{ws}/resumo", headers={"X-Request-Id": "req-teste-401"})
        assert r401.status_code == 401
        assert r401.headers.get("X-Request-Id") == "req-teste-401"
        assert r401.json() == {
            "detail": "Entre na sua conta para continuar.",
            "error_code": ErrorCode.AUTH_REQUIRED.value,
        }

        # 401 credencial inválida
        r_cred = c.post("/api/login", json={"usuario": login_op, "senha": "errada"})
        assert r_cred.status_code == 401
        assert r_cred.headers.get("X-Request-Id")
        assert r_cred.json()["error_code"] == ErrorCode.AUTH_INVALID_CREDENTIALS.value
        assert r_cred.json()["detail"]

        # 429 rate-limit após excesso de tentativas
        usuario_bloqueio = f"bloqueio_{secrets.token_hex(4)}"
        for _ in range(auth.LIMITE_TENTATIVAS):
            c.post("/api/login", json={"usuario": usuario_bloqueio, "senha": "errada"})
        r429 = c.post("/api/login", json={"usuario": usuario_bloqueio, "senha": "errada"})
        auth._erros_login.pop(usuario_bloqueio, None)
        assert r429.status_code == 429
        assert r429.headers.get("X-Request-Id")
        assert r429.json()["error_code"] == ErrorCode.AUTH_RATE_LIMITED.value

        # Login como operador -> 403 ao chamar ação restrita a admin
        assert c.post("/api/login", json={"usuario": login_op, "senha": "senha-segura-1"}).status_code == 200
        r403 = c.post("/api/clientes", json={"nome": "Teste"})
        assert r403.status_code == 403
        assert r403.headers.get("X-Request-Id")
        assert r403.json()["error_code"] == ErrorCode.AUTH_FORBIDDEN.value

        # Login como revisor -> 400 em ação inválida na conciliação
        assert c.post("/api/login", json={"usuario": login_rev, "senha": "senha-segura-1"}).status_code == 200
        eid = db.x("INSERT INTO envios(ws, nome, status, total) VALUES(?,'err.pdf','concluido',1)", (ws,))
        nid = originais.inserir("notas", {"ws": ws, "numero": "99901", "cnpj_prestador": "87000001100178",
                                          "status": "divergente", "envio_id": eid}, {"xml": "<a/>"})
        div_id = db.x("""INSERT INTO divergencias(ws, nota_id, regra, severidade, mensagem, status, criado_em)
                         VALUES(?,?,'SEM_CONTRATO','critica','Teste','aberta',?)""", (ws, nid, db.agora()))
        r400 = c.post(f"/api/divergencias/{div_id}/decisao", json={"acao": "rejeitar", "comentario": "ok"})
        assert r400.status_code == 400
        assert r400.headers.get("X-Request-Id")
        assert r400.json()["error_code"] == ErrorCode.VALIDATION_ERROR.value

        # 404 para recurso inexistente mantém formato padrão e X-Request-Id no header
        r_inex = c.get("/api/docs/999999999", headers={"X-Request-Id": "req-1"})
        assert r_inex.status_code == 404
        assert r_inex.headers.get("X-Request-Id") == "req-1"
        assert r_inex.json() == {"detail": "Não encontrado.", "error_code": ErrorCode.NOT_FOUND.value}


def test_igualdade_404_com_request_ids_diferentes():
    seed.semear()
    cid_a = seed.criar_conta(f"Empresa A Erros {secrets.token_hex(4)}")
    ws_a = seed.criar_cliente("Cliente A", conta_id=cid_a)
    login_a = f"ua_{secrets.token_hex(4)}"
    auth.criar_usuario(cid_a, login_a, "Pessoa A", "senha-segura-1", "admin")
    eid = db.x("INSERT INTO envios(ws, nome, status, total) VALUES(?, 'doc.pdf', 'concluido', 1)", (ws_a,))
    did = originais.inserir("docs", {"envio_id": eid, "ws": ws_a, "tipo": "Contrato", "conf": 90,
                                     "pag_ini": 1, "pag_fim": 1, "status": "confirmado", "criado_em": db.agora()},
                            {"pessoa": "Segredo"})

    cid_b = seed.criar_conta(f"Empresa B Erros {secrets.token_hex(4)}")
    seed.criar_cliente("Cliente B", conta_id=cid_b)
    login_b = f"ub_{secrets.token_hex(4)}"
    auth.criar_usuario(cid_b, login_b, "Pessoa B", "senha-segura-1", "admin")

    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": login_b, "senha": "senha-segura-1"}).status_code == 200
        r_outro = c.get(f"/api/docs/{did}", headers={"X-Request-Id": "rid-alpha"})
        r_inexistente = c.get("/api/docs/999999999", headers={"X-Request-Id": "rid-beta"})
        assert r_outro.status_code == 404
        assert r_inexistente.status_code == 404
        assert r_outro.text == r_inexistente.text
        assert r_outro.headers.get("X-Request-Id") == "rid-alpha"
        assert r_inexistente.headers.get("X-Request-Id") == "rid-beta"


def test_handler_500_nao_vaza_detalhes_internos():
    mini = FastAPI()
    register_error_handlers(mini)

    @mini.get("/quebrar")
    def quebrar():
        raise RuntimeError("segredo interno /var/lib/concilia")

    @mini.get("/dominio")
    def dominio():
        raise RateLimitError("Muitas tentativas.", headers={"Retry-After": "10"})

    with TestClient(mini, raise_server_exceptions=False) as c:
        r500 = c.get("/quebrar")
        assert r500.status_code == 500
        assert r500.headers.get("X-Request-Id")
        assert r500.json() == {"detail": "Erro interno inesperado.", "error_code": ErrorCode.INTERNAL_ERROR.value}
        assert "segredo interno" not in r500.text

        r429 = c.get("/dominio")
        assert r429.status_code == 429
        assert r429.headers.get("Retry-After") == "10"
        assert r429.headers.get("X-Request-Id")
        assert r429.json() == {"detail": "Muitas tentativas.", "error_code": ErrorCode.AUTH_RATE_LIMITED.value}


def test_integracao_dominio_e_sanitizacao_erp():
    try:
        validar_token_integracao("cai_inexistente")
        assert False, "esperava AuthenticationError"
    except AuthenticationError as exc:
        assert exc.code == ErrorCode.INTEGRATION_AUTH_INVALID
        assert exc.status_code == 401

    seed.semear()
    cid = seed.criar_conta(f"Empresa ERP Erros {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cliente ERP Erros", conta_id=cid)
    token = gerar_token()
    db.x(
        """INSERT INTO integracoes(nome, ws, token_hash, token_prefix, permissoes, ativa, criada_em)
           VALUES('Teste Erro ERP', ?, ?, ?, '["results:read"]', 1, ?)""",
        (ws, hash_token(token), token[:12], db.agora()),
    )
    integracao = validar_token_integracao(token)
    assert integracao["ws"] == ws
    try:
        verificar_escopo_integracao(integracao, "documents:write")
        assert False, "esperava AuthorizationError"
    except AuthorizationError as exc:
        assert exc.code == ErrorCode.INTEGRATION_FORBIDDEN
        assert exc.status_code == 403

    sanitizado = _sanitizar_envio({"id": 1, "status": "recusado", "erro": "[DUPLICATE_DOCUMENT] já existe"})
    assert sanitizado["erro_codigo"] == ErrorCode.DUPLICATE_DOCUMENT.value
    assert "erro" not in sanitizado
