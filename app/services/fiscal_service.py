"""Serviço de consulta e revelação auditada de documentos fiscais XML/DANFE (55, 65 e 57)."""
from __future__ import annotations

import json

from .. import db, originais
from ..core.errors import DomainValidationError, ResourceNotFoundError
from .common import fiscal_publico, obter_workspace, registrar_acesso_original


def listar_documentos_fiscais(ws: str, modelo: str = "") -> list[dict]:
    obter_workspace(ws)
    if modelo and modelo not in ("55", "65", "57"):
        raise DomainValidationError("Modelo fiscal não suportado")
    sql = (
        """SELECT id, ws, envio_id, nome_arquivo, sha256, modelo, tipo,
                  versao, numero, chave, emissao, emissor, destinatario, criado_em
           FROM documentos_fiscais WHERE ws=?"""
    )
    args = [ws]
    if modelo:
        sql += " AND modelo=?"
        args.append(modelo)
    sql += " ORDER BY id DESC"
    return db.q(sql, tuple(args))


def detalhar_documento_fiscal(fid: int) -> dict:
    d = db.q("SELECT * FROM documentos_fiscais WHERE id=?", (fid,), um=True)
    if not d:
        raise ResourceNotFoundError("Documento fiscal não encontrado")
    return fiscal_publico(d, originais.fiscal_visivel(json.loads(d["dados"])))


def revelar_documento_fiscal(usuario: dict, fid: int, motivo) -> dict:
    d = db.q("SELECT * FROM documentos_fiscais WHERE id=?", (fid,), um=True)
    if not d:
        raise ResourceNotFoundError("Não encontrado.")
    registrar_acesso_original(usuario, d["ws"], motivo, f"documento fiscal:{fid}")
    return fiscal_publico(d, json.loads(originais.abrir("documentos_fiscais", d)["dados"]))
