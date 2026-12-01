"""Testes unitários em memória para o núcleo de domínio puro (ARQ. 03)."""
import pytest

from app import danfe, fiscal_xml_comum
from app.core.errors import DomainValidationError
from app.domain.conciliacao import aditivos_do_contrato, avaliar_nota
from app.domain.documentos import identificar_subtipo, verificar_integridade
from app.domain.estados import (
    EnvioStatus,
    perfil_autorizado,
    pode_cancelar_envio,
    pode_desbloquear_reserva,
    pode_retomar_envio,
    validar_decisao_divergencia,
    validar_transicao_envio,
)
from app.domain.fiscal import validar_modelo_fiscal
from app.domain.shared import (
    chave_nome,
    cnpj_valido,
    cpf_valido,
    dv_chave_acesso,
    extrair_datas_iso,
    normalizar_maiusculo,
    normalizar_texto,
    parse_competencia,
    parse_valor_monetario,
    status_chave_acesso,
)


def test_shared_vos_normalizacao_e_validadores():
    assert normalizar_texto("Serviço de Limpeza") == "servico de limpeza"
    assert normalizar_maiusculo("Nota Fiscal de Serviços") == "NOTA FISCAL DE SERVICOS"
    assert chave_nome("CTR-001 / 2026") == "ctr0012026"

    assert cnpj_valido("87.000.001/1001-78") is True
    assert cnpj_valido("11.111.111/1111-11") is False
    assert cpf_valido("529.982.247-25") is True
    assert cpf_valido("111.111.111-11") is False

    assert parse_valor_monetario("R$ 4.250,50") == 4250.5
    assert parse_valor_monetario("4250.50") == 4250.5
    assert parse_valor_monetario("sem valor") is None

    assert extrair_datas_iso("De 01/02/2026a 2026-12-31") == ["2026-02-01", "2026-12-31"]
    assert parse_competencia("08/2026") == "2026-08"
    assert parse_competencia("2026-08") == "2026-08"


def test_consistencia_dv_chave_acesso_entre_danfe_e_xml():
    base43 = "26260387000001100178" + "55" + "001" + "000000123" + "1" + "12345678"
    assert len(base43) == 43
    dv = dv_chave_acesso(base43)
    chave = base43 + dv

    assert danfe.dv_chave(base43) == dv
    assert status_chave_acesso(chave, "55") == "valida"
    assert fiscal_xml_comum.chave_status(chave, "55") == "valida"
    assert fiscal_xml_comum.chave_status(chave, "57") == "modelo_divergente"
    assert fiscal_xml_comum.chave_status(base43 + str((int(dv) + 1) % 10), "55") == "digito_verificador_invalido"


def test_fsm_estados_envio_divergencia_perfil_e_reserva():
    assert validar_transicao_envio("fila", "processando") == EnvioStatus.PROCESSANDO
    assert validar_transicao_envio("falhou", "fila") == EnvioStatus.FILA
    with pytest.raises(DomainValidationError):
        validar_transicao_envio("concluido", "fila")

    assert pode_cancelar_envio("fila") is True
    assert pode_cancelar_envio("concluido") is False
    assert pode_retomar_envio("falhou") is True
    assert pode_retomar_envio("processando") is False

    status, comentario = validar_decisao_divergencia("aprovar", " ok ")
    assert status.value == "aprovada" and comentario == "ok"
    with pytest.raises(DomainValidationError):
        validar_decisao_divergencia("rejeitar", "ok")

    assert pode_desbloquear_reserva("indeterminado", None) is True
    assert pode_desbloquear_reserva("indeterminado", 99) is False
    assert pode_desbloquear_reserva("processando", None) is False

    assert perfil_autorizado("admin", "revisor") is True
    assert perfil_autorizado("operador", "revisor") is False


def test_conciliacao_pura_em_memoria():
    cnpj = "87000001100178"
    contratos = [{
        "id": 10,
        "numero": "CTR-001",
        "cnpj_prestador": cnpj,
        "cnpj_tomador": "87000999199999",
        "objeto": "Limpeza e conservação predial",
        "valor_mensal": 4000.0,
        "vigencia_inicio": "2026-01-01",
        "vigencia_fim": "2026-12-31",
    }]
    aditivos = [{
        "id": 20,
        "numero": "AD-01",
        "contrato_ref": "CTR-001",
        "cnpj_prestador": cnpj,
        "valor_adicional": 500.0,
        "vigencia_inicio": "2026-06-01",
        "vigencia_fim": "2026-12-31",
    }]
    nota = {
        "id": 1,
        "numero": "101",
        "cnpj_prestador": cnpj,
        "nome_prestador": "Fornecedor Teste",
        "cnpj_tomador": "87000999199999",
        "data_emissao": "2026-08-10",
        "valor": 4400.0,
        "descricao": "Limpeza predial mensal",
        "contrato_ref": "CTR 001",
    }
    assert len(aditivos_do_contrato(contratos[0], aditivos)) == 1
    achados, contrato, obs = avaliar_nota(nota, contratos, aditivos, [nota], tolerancia=0.0)
    assert achados == []
    assert contrato["id"] == 10
    assert obs and "AD-01" in obs

    nota_acima = {**nota, "valor": 5000.0}
    achados_acima, _, _ = avaliar_nota(nota_acima, contratos, aditivos, [nota_acima], tolerancia=0.0)
    assert [a[0] for a in achados_acima] == ["VALOR_DIVERGENTE"]


def test_documentos_e_modelo_fiscal_puros():
    sub = identificar_subtipo("DANFE DOCUMENTO AUXILIAR DA NOTA FISCAL ELETRONICA CHAVE DE ACESSO")
    assert sub["subtipo"] == "danfe"

    pags = [
        {"n": 1, "texto": "Contrato de prestacao\nPagina 1 de 3"},
        {"n": 2, "texto": "Clausula segunda\nPagina 3 de 3"},
    ]
    assert any("Documento incompleto" in p for p in verificar_integridade(pags))

    assert validar_modelo_fiscal("55") == "55"
    assert validar_modelo_fiscal("") == ""
    with pytest.raises(DomainValidationError):
        validar_modelo_fiscal("99")
