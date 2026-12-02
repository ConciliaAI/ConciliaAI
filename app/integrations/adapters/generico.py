"""Adaptador JSON genérico, independente de fabricante ou ERP."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class AdaptadorGenericoERP:
    """Expõe resultados no contrato JSON neutro da API ERP v1.

    O adaptador usa allowlists explícitas: novos campos internos não passam
    automaticamente para o ERP. Adaptadores específicos podem implementar o
    mesmo contrato sem alterar o pipeline ou a API canônica.
    """

    identificador = "generico"
    versao = "1"

    _CAMPOS_RAIZ = ("envio_id", "documentos_identificados", "notas_nfse", "documentos_fiscais", "observacao")
    _CAMPOS_DOCUMENTO = (
        "id", "tipo", "conf", "pag_ini", "pag_fim", "status", "criado_em",
        "subtipo", "subtipo_revisao",
    )
    _CAMPOS_NFSE = (
        "id", "numero", "data_emissao", "competencia", "valor", "valor_liquido",
        "status", "origem",
    )
    _CAMPOS_FISCAL = (
        "id", "modelo", "tipo", "versao", "numero", "chave", "emissao", "criado_em",
    )

    @staticmethod
    def _projetar(item: Mapping[str, Any], campos: tuple[str, ...]) -> dict[str, Any]:
        return {campo: item[campo] for campo in campos if campo in item}

    def serializar_resultados(self, dados: Mapping[str, Any]) -> dict[str, Any]:
        """Normaliza o resultado canônico sem propagar atributos não autorizados."""
        documentos = dados.get("documentos_identificados", [])
        notas = dados.get("notas_nfse", [])
        fiscais = dados.get("documentos_fiscais", [])
        if not isinstance(documentos, (list, tuple)) or not isinstance(notas, (list, tuple)) or not isinstance(fiscais, (list, tuple)):
            raise ValueError("Coleções de resultados ERP devem ser listas.")
        if not all(isinstance(x, Mapping) for x in (*documentos, *notas, *fiscais)):
            raise ValueError("Cada item de resultado ERP deve ser um objeto.")
        return {
            "envio_id": dados["envio_id"],
            "documentos_identificados": [self._projetar(x, self._CAMPOS_DOCUMENTO) for x in documentos],
            "notas_nfse": [self._projetar(x, self._CAMPOS_NFSE) for x in notas],
            "documentos_fiscais": [self._projetar(x, self._CAMPOS_FISCAL) for x in fiscais],
            "observacao": str(dados.get("observacao", "")),
        }
