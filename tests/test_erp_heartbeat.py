"""Testes de longa duração para renovação da lease da API ERP."""
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.integrations.security import hash_token


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _integration(client):
    client.cookies.clear()
    login = client.post("/api/login", json={"usuario": "admin", "senha": "admin123"})
    assert login.status_code == 200, login.text
    created = client.post(
        "/api/integracoes",
        json={"nome": "ERP heartbeat", "ws": "horizonte", "permissoes": ["documents:write"]},
    )
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    return token, {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "heartbeat-longo-001",
    }


def test_heartbeat_renova_lease_durante_pipeline_prolongado(client, monkeypatch):
    """Uma execução maior que a lease inicial deve continuar válida pelo heartbeat."""
    from app.integrations import erp

    # Reduzimos os intervalos no teste para não esperar 90 segundos reais.
    monkeypatch.setattr(erp, "LEASE_SEGUNDOS", 0.15)
    monkeypatch.setattr(erp, "HEARTBEAT_SEGUNDOS", 0.02)

    token, headers = _integration(client)
    integracao = db.q(
        "SELECT id FROM integracoes WHERE token_hash=?",
        (hash_token(token),),
        um=True,
    )
    inicio = time.time()
    envio_criado = {}

    def pipeline_lento(ws, arquivos, **kwargs):
        # Simula uma etapa de ingestão que ultrapassa várias vezes a lease inicial.
        time.sleep(0.38)

        def criar(conn):
            cur = conn.execute(
                "INSERT INTO envios(ws, nome, origem, criado_em, status) VALUES(?,?,?,?,?)",
                (ws, "heartbeat.pdf", "ERP", db.agora(), "fila"),
            )
            envio_id = cur.lastrowid
            kwargs["ao_criar_envio"](conn, envio_id)
            return envio_id

        envio_id = db.transacao(criar)
        envio_criado["id"] = envio_id
        return {
            "envio_id": envio_id,
            "status": "fila",
            "documentos_aceitos": 1,
            "documentos_xml": 0,
            "arquivos_com_paginas": 1,
            "paginas_enfileiradas": 1,
            "arquivos_duplicados": 0,
            "somente_duplicados": False,
        }

    monkeypatch.setattr(erp.pipeline, "criar_envio", pipeline_lento)

    response = client.post(
        "/api/erp/v1/documents",
        headers=headers,
        files={"arquivos": ("heartbeat.pdf", b"conteudo heartbeat", "application/pdf")},
    )

    assert response.status_code == 202, response.text
    reserva = db.q(
        """SELECT status, envio_id, heartbeat_em, lease_expires_at
           FROM integracao_requisicoes WHERE integracao_id=? AND chave=?""",
        (integracao["id"], headers["Idempotency-Key"]),
        um=True,
    )
    assert reserva["status"] == "concluido"
    assert reserva["envio_id"] == envio_criado["id"]
    assert reserva["heartbeat_em"] > inicio
    # A finalização só pode ocorrer com uma lease válida; o sucesso após 0,38s
    # comprova que o heartbeat renovou a reserva além do prazo inicial de 0,15s.
    assert reserva["lease_expires_at"] > time.time()
