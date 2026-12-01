"""Testes dos contratos internos (dataclasses/Protocols) e DTOs Pydantic HTTP (ARQ. 05)."""
from dataclasses import FrozenInstanceError

import pytest
from fastapi.testclient import TestClient

from app import arquivos, ia, notificacoes, ocr
from app.api.schemas import (
    ErpEnvioItemResponse,
    ErpResultadosResponse,
    IntegracaoPublicaResponse,
    UsuarioPublicoResponse,
)
from app.core.errors import ErrorCode
from app.domain.contracts import (
    AIProviderPort,
    ArquivoRecebido,
    FileStoragePort,
    IntegracaoAutenticada,
    NotificationPort,
    OCRPort,
    ResultadoConciliacao,
    ResultadoIngestao,
    ResultadoSubtipo,
    UsuarioAutenticado,
)
from app.main import app


def test_rotas_post_json_expoem_schemas_nomeados_no_openapi():
    openapi = app.openapi()
    schemas = openapi["components"]["schemas"]
    com_json = 0

    for caminho, operacoes in openapi["paths"].items():
        post = operacoes.get("post")
        if not post or "requestBody" not in post:
            continue
        conteudo = post["requestBody"].get("content", {})
        if "application/json" not in conteudo:
            continue
        com_json += 1
        schema = conteudo["application/json"]["schema"]
        ref = schema.get("$ref")
        if not ref and "anyOf" in schema:
            ref = next((item.get("$ref") for item in schema["anyOf"] if "$ref" in item), None)
        assert ref and ref.startswith("#/components/schemas/"), f"{caminho}: {schema}"
        nome = ref.rsplit("/", 1)[-1]
        assert schemas[nome].get("properties"), f"{caminho} -> {nome} sem properties"

    assert com_json >= 14


def test_dataclasses_de_contrato_imutaveis_e_portas_em_runtime():
    usuario = UsuarioAutenticado(usuario="revisor", nome="Revisora", perfil="revisor", conta_id="demo")
    with pytest.raises(FrozenInstanceError):
        usuario.perfil = "admin"  # type: ignore[misc]
    assert UsuarioAutenticado.from_dict(usuario.to_dict()) == usuario

    integracao = IntegracaoAutenticada(id=7, ws="horizonte", nome="ERP", permissoes=("results:read",))
    with pytest.raises(FrozenInstanceError):
        integracao.ws = "outro"  # type: ignore[misc]
    assert IntegracaoAutenticada.from_dict(integracao.to_dict()) == integracao

    arq = ArquivoRecebido(nome="nota.xml", conteudo=b"<xml/>")
    ing = ResultadoIngestao(
        envio_id=1, status="concluido", documentos_aceitos=1, documentos_xml=1,
        arquivos_com_paginas=0, paginas_enfileiradas=0, arquivos_duplicados=0, somente_duplicados=False,
    )
    sub = ResultadoSubtipo(
        subtipo="nfse", pontuacao=10, evidencias=("Sigla NFS-e",),
        alternativas=(), revisao_necessaria=False,
    )
    conc = ResultadoConciliacao(notas=3, com_divergencia=1)
    assert arq.nome == "nota.xml"
    assert ResultadoIngestao.from_dict(ing.to_dict()) == ing
    assert ResultadoSubtipo.from_dict(sub.to_dict()) == sub
    assert conc.to_dict() == {"notas": 3, "com_divergencia": 1}

    assert isinstance(arquivos, FileStoragePort)
    assert isinstance(ocr, OCRPort)
    assert isinstance(ia, AIProviderPort)
    assert isinstance(notificacoes, NotificationPort)


def test_response_schemas_filtra_campos_sensiveis_e_internos():
    user_out = UsuarioPublicoResponse.model_validate({
        "usuario": "op",
        "nome": "Operador",
        "perfil": "operador",
        "senha_hash": "segredo-sal-hash",
    }).model_dump()
    assert set(user_out) == {"usuario", "nome", "perfil"}

    integ_out = IntegracaoPublicaResponse.model_validate({
        "id": 1,
        "nome": "ERP X",
        "workspace": "horizonte",
        "token_prefix": "cai_abc",
        "permissoes": ["results:read"],
        "ativa": True,
        "criada_em": "2026-01-01T00:00:00Z",
        "token_hash": "hash-secreto",
    }).model_dump()
    assert "token_hash" not in integ_out

    erp_envio = ErpEnvioItemResponse.model_validate({
        "id": 5,
        "status": "falhou",
        "erro": "/caminho/privado/cpf.pdf",
        "nome": "CPF 123.456.789-00.pdf",
        "origem": "texto sensivel",
        "erro_codigo": "PROCESSING_FAILED",
        "erro_mensagem": "Consulte o suporte.",
    }).model_dump()
    assert not ({"erro", "nome", "origem"} & set(erp_envio))

    erp_res = ErpResultadosResponse.model_validate({
        "envio_id": 5,
        "documentos_identificados": [{
            "id": 1, "tipo": "Nota fiscal de serviço", "conf": 95,
            "pag_ini": 1, "pag_fim": 1, "status": "confirmado",
            "privado": "cipher", "texto": "CPF 111",
        }],
        "notas_nfse": [{
            "id": 2, "numero": "100", "valor": 1000.0,
            "xml": "<xml>bruto</xml>", "privado": "cipher",
        }],
        "documentos_fiscais": [{
            "id": 3, "modelo": "55", "tipo": "nfe",
            "privado": "cipher",
        }],
        "observacao": "ok",
    }).model_dump()
    assert "privado" not in erp_res["documentos_identificados"][0]
    assert "texto" not in erp_res["documentos_identificados"][0]
    assert "xml" not in erp_res["notas_nfse"][0]
    assert "privado" not in erp_res["notas_nfse"][0]
    assert "privado" not in erp_res["documentos_fiscais"][0]


def test_http_ignora_extras_seguros_e_mantem_validacao_400():
    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": ["admin"], "senha": "x"}).status_code == 400
        assert c.post("/api/login", json={"usuario": "admin", "senha": "admin123"}).status_code == 200

        r_cfg = c.post("/api/ws/horizonte/config", json={"cpf": False, "contato": False, "campo_desconhecido": 123})
        assert r_cfg.status_code == 200
        assert r_cfg.json()["cpf"] == "1"

        r_limiar = c.post("/api/ws/horizonte/config", json={"limiar": "invalido"})
        assert r_limiar.status_code == 400
        assert r_limiar.json()["error_code"] == ErrorCode.VALIDATION_ERROR.value
