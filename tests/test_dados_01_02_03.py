"""DADOS.01–03: integridade, modelo canônico e aritmética monetária.

Não modifica registros legados nem depende de um servidor de Storage.
"""
from __future__ import annotations

import hashlib
import secrets
from decimal import Decimal

import pytest

from app import arquivos, conciliacao, config, db, fiscal, seed
from app.core.errors import DomainValidationError, ResourceNotFoundError
from app.domain.canonico import normalizar
from app.domain.conciliacao import avaliar_nota
from app.domain.monetario import dinheiro, limite_com_tolerancia, texto_dinheiro
from app.services import canonico_service, integridade_service


def _ws():
    conta = seed.criar_conta("Dados teste " + secrets.token_hex(4))
    return seed.criar_cliente("Cliente dados " + secrets.token_hex(4), "", None, conta_id=conta)


def test_dados01_manifesto_autenticado_detecta_substituicao(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DADOS", tmp_path)
    ws = _ws()
    pasta = tmp_path / "envios" / ("teste_" + secrets.token_hex(5))
    caminho = pasta / "000_original.pdf"
    original = b"%PDF-1.4\nmaterial sintetico original"
    arquivos.gravar(caminho, original)
    m = integridade_service.registrar(ws, 123456789, str(caminho), "original.pdf", original)
    assert m["sha256"] == hashlib.sha256(original).hexdigest()
    assert m["tamanho"] == len(original)
    assert arquivos.ler(caminho) == original
    assert integridade_service.conferir(str(caminho), original) is True
    assert integridade_service.listar(ws, 123456789)[0]["nome"] == "original.pdf"
    with pytest.raises(DomainValidationError):
        integridade_service.registrar(ws, 123456789, str(caminho), "original.pdf", b"diferente")
    # Até quem cifrar novamente com a chave correta não consegue mudar o original
    # sem ser detectado pelo manifesto persistido.
    arquivos.gravar(caminho, b"%PDF-1.4\nsubstituido")
    with pytest.raises(DomainValidationError):
        arquivos.ler(caminho)


def test_dados01_legado_sem_manifesto_continua_legivel(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DADOS", tmp_path)
    caminho = tmp_path / "envios" / ("legado_" + secrets.token_hex(5)) / "documento.pdf"
    arquivos.gravar(caminho, b"legado")
    assert integridade_service.conferir(str(caminho), b"legado") is False
    assert arquivos.ler(caminho) == b"legado"


def test_dados02_canonico_nota_contrato_aditivo_persistidos():
    ws = _ws()
    cnpj = "87000001100178"
    nota = {"numero": "101", "cnpj_prestador": cnpj, "cnpj_tomador": "87000999199999",
            "nome_prestador": "Fornecedor sintético", "data_emissao": "2026-12-01",
            "valor": 0.3, "descricao": "Limpeza"}
    nid, nova = conciliacao.salvar_nota(ws, nota, "pdf", None)
    assert nova
    n = canonico_service.consultar(ws, "notas", nid)
    assert n["versao"] == "1.0" and n["familia"] == "nfse"
    assert n["valores"]["total"] == "0.30"
    assert db.q("SELECT valor_decimal FROM notas WHERE id=?", (nid,), um=True)["valor_decimal"] == "0.30"

    cid = conciliacao.salvar_contrato(ws, {
        "numero": "CTR-CAN", "cnpj_prestador": cnpj,
        "objeto": "Limpeza", "valor_mensal": 100.01,
    }, None, None)
    assert canonico_service.consultar(ws, "contratos", cid)["valores"]["total"] == "100.01"
    assert db.q("SELECT valor_mensal_decimal FROM contratos WHERE id=?", (cid,), um=True)["valor_mensal_decimal"] == "100.01"

    aid = conciliacao.salvar_aditivo(ws, {
        "numero": "ADT-CAN", "contrato_ref": "CTR-CAN", "cnpj_prestador": cnpj,
        "valor_adicional": 0.2,
    }, None, None)
    assert canonico_service.consultar(ws, "aditivos", aid)["valores"]["total"] == "0.20"
    assert db.q("SELECT valor_adicional_decimal FROM aditivos WHERE id=?", (aid,), um=True)["valor_adicional_decimal"] == "0.20"


def test_dados02_isolamento_na_consulta_canonica():
    ws1, ws2 = _ws(), _ws()
    n, _ = conciliacao.salvar_nota(ws1, {
        "numero": "CAN-2", "cnpj_prestador": "87000001100178", "valor": 1.2,
    }, "pdf", None)
    assert canonico_service.consultar(ws2, "notas", n) is None
    with pytest.raises(ResourceNotFoundError):
        canonico_service.registrar(ws2, "notas", n, {"numero": "CAN-2", "valor": 1.2})


def test_dados02_modelo_dfe_preserva_proveniencia_mascarada():
    visivel = {
        "tipo": "nfe", "modelo": "55", "sha256": "a" * 64,
        "campos": {"numero": "77", "emissao": "2026-12-01",
                   "emitente": {"cnpj": "87000001100178", "nome": "Empresa"},
                   "destinatario": {"cnpj": "87000999199999", "nome": "Cliente"},
                   "valor_total": "12.30"},
        "itens": [], "proveniencia": {"valor_total": {"caminho_xml": "//NFe/infNFe/total/ICMSTot/vNF"}},
    }
    c = normalizar("nfe", visivel)
    assert c["modelo"] == "55" and c["valores"]["total"] == "12.30"
    assert c["proveniencia"]["valor_total"]["caminho_xml"].endswith("/vNF")
    assert c["sha256"] == "a" * 64


def test_dados03_decimal_sem_erro_binario_e_arredondamento():
    assert dinheiro("0.1") + dinheiro("0.2") == Decimal("0.30")
    assert texto_dinheiro("R$ 1.234,565") == "1234.57"
    assert texto_dinheiro(1.005) == "1.01"
    assert limite_com_tolerancia("100.01", "5", ["0.20", "0.10"]) == Decimal("105.31")
    with pytest.raises(DomainValidationError):
        dinheiro("NaN")
    with pytest.raises(DomainValidationError):
        limite_com_tolerancia("100", "101")


def test_dados03_regra_exata_respeita_um_centavo():
    cnpj = "87000001100178"
    contrato = {"id": 1, "numero": "CTR-DEC", "cnpj_prestador": cnpj,
                "cnpj_tomador": None, "objeto": None,
                "valor_mensal": 100.00, "valor_mensal_decimal": "100.00",
                "vigencia_inicio": None, "vigencia_fim": None}
    nota = {"id": 2, "numero": "NF-DEC", "cnpj_prestador": cnpj,
            "cnpj_tomador": None, "nome_prestador": "Empresa",
            "data_emissao": "2026-12-01", "valor": 100.0,
            "valor_decimal": "100.01", "descricao": None, "contrato_ref": None}
    achados, _, _ = avaliar_nota(nota, [contrato], [], [nota], 0)
    assert [a[0] for a in achados] == ["VALOR_DIVERGENTE"]
    nota["valor_decimal"] = "100.00"
    achados, _, _ = avaliar_nota(nota, [contrato], [], [nota], 0)
    assert achados == []


def test_dados03_nfse_preserva_centavos_direto_do_xml():
    from tests.test_conciliacao import NOTA_NACIONAL
    original = NOTA_NACIONAL.replace(b"4000.00", b"4000.015")
    nota = fiscal.ler_nfse_xml(original)
    assert nota["valor_decimal"] == "4000.02"
    assert nota["valor_liquido_decimal"] == "4000.02"
    ws = _ws()
    nid, _ = conciliacao.salvar_nota(ws, nota, "xml", None, xml=original.decode())
    gravada = db.q("SELECT valor_decimal,valor_liquido_decimal FROM notas WHERE id=?",
                   (nid,), um=True)
    assert gravada["valor_decimal"] == "4000.02"
    assert gravada["valor_liquido_decimal"] == "4000.02"
    assert canonico_service.consultar(ws, "notas", nid)["valores"]["total"] == "4000.02"
