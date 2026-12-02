"""Testes do contrato canônico dos adaptadores ERP."""
import pytest

from app.integrations.adapters import obter_adaptador


def test_adaptador_generico_preserva_contrato_json_v1():
    adaptador = obter_adaptador()
    dados = {
        "envio_id": 42,
        "documentos_identificados": [{"id": 1, "tipo": "NF-e", "status": "concluido", "campo_interno": "nao_exportar"}],
        "notas_nfse": [{"id": 2, "numero": "123", "valor": 99.5, "cpf": "nao_exportar"}],
        "documentos_fiscais": [{"id": 3, "modelo": "55", "chave": "chave-fiscal", "xml_bruto": "nao_exportar"}],
        "observacao": "Consulta parcial enquanto OCR termina.",
        "caminho_arquivo": "/interno/nao_exportar",
    }

    resposta = adaptador.serializar_resultados(dados)

    assert adaptador.identificador == "generico"
    assert adaptador.versao == "1"
    assert resposta == {
        "envio_id": 42,
        "documentos_identificados": [{"id": 1, "tipo": "NF-e", "status": "concluido"}],
        "notas_nfse": [{"id": 2, "numero": "123", "valor": 99.5}],
        "documentos_fiscais": [{"id": 3, "modelo": "55", "chave": "chave-fiscal"}],
        "observacao": "Consulta parcial enquanto OCR termina.",
    }
    assert "cpf" not in str(resposta)
    assert "xml_bruto" not in str(resposta)
    assert "caminho_arquivo" not in resposta


def test_adaptador_generico_rejeita_estrutura_invalida():
    adaptador = obter_adaptador()
    with pytest.raises(ValueError):
        adaptador.serializar_resultados({"envio_id": 1, "documentos_identificados": {"id": 1}})


def test_registro_nao_carrega_adaptador_arbitrario():
    with pytest.raises(ValueError):
        obter_adaptador("modulo_externo_nao_registrado")
