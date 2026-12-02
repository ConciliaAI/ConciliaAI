"""DADOS.02 — persistência aditiva da visão canônica de documentos.

Os registros canônicos não substituem a estrutura existente nem expõem originais
criptografados. O vínculo é validado na tabela de origem e workspace informado.
"""
from __future__ import annotations

import json

from .. import db
from ..core.errors import ResourceNotFoundError
from ..domain.canonico import VERSAO, normalizar

TABELAS = {"notas": "nfse", "contratos": "contrato", "aditivos": "aditivo",
           "documentos_fiscais": None}


def registrar(ws: str, tabela: str, rid: int, dados_visiveis: dict,
              *, sha256: str | None = None) -> dict:
    if tabela not in TABELAS:
        raise ValueError("Tipo de origem canônica não suportado.")
    real = db.q(f"SELECT ws FROM {tabela} WHERE id=?", (rid,), um=True)
    if not real or real["ws"] != ws:
        raise ResourceNotFoundError("Registro fiscal não encontrado.")
    tipo = TABELAS[tabela] or dados_visiveis.get("tipo")
    can = normalizar(tipo, dados_visiveis, sha256=sha256)
    serial = json.dumps(can, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    db.x("""INSERT INTO registros_canonicos(origem_tabela,origem_id,ws,versao,dados_json,criado_em)
             VALUES(?,?,?,?,?,?)
             ON CONFLICT(origem_tabela,origem_id) DO UPDATE SET
                dados_json=excluded.dados_json, versao=excluded.versao
                WHERE registros_canonicos.ws=excluded.ws""",
         (tabela, rid, ws, VERSAO, serial, db.agora()))
    return can


def consultar(ws: str, tabela: str, rid: int) -> dict | None:
    if tabela not in TABELAS:
        raise ValueError("Tipo de origem canônica não suportado.")
    linha = db.q("""SELECT dados_json FROM registros_canonicos
                WHERE ws=? AND origem_tabela=? AND origem_id=?""",
                 (ws, tabela, rid), um=True)
    return json.loads(linha["dados_json"]) if linha else None
