"""Utilitários compartilhados entre os serviços de aplicação (zero dependência HTTP)."""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from .. import anonimizar, auth, config, db, originais
from ..core.errors import (
    AuthenticationError,
    AuthorizationError,
    DomainValidationError,
    ErrorCode,
    ResourceNotFoundError,
)
from ..domain.documentos import ROTULOS_SUBTIPOS
from ..domain.estados import HIERARQUIA_PERFIS, NOMES_PERFIS, perfil_autorizado
from ..domain.shared import fmt_cnpj

SEM_CACHE = {"Cache-Control": "no-store"}
REVELAR_MINUTOS = 30  # depois de pedir com motivo, o revisor vê as imagens sem máscara por este tempo


def workspace_da_conta(ws: str, conta_id: str) -> bool:
    return bool(db.q("SELECT 1 FROM workspaces WHERE id=? AND conta_id=?", (ws, conta_id)))


def obter_workspace(ws: str) -> dict:
    w = db.q("SELECT * FROM workspaces WHERE id=?", (ws,), um=True)
    if not w:
        raise ResourceNotFoundError("Cliente não encontrado")
    return w


def obter_doc(did: int) -> dict:
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    if not d:
        raise ResourceNotFoundError("Documento não encontrado")
    return d


def exigir_dono_workspace(ws: str, conta_id: str) -> None:
    """Segunda conferência em operações sensíveis: usa a empresa do registro encontrado."""
    if not workspace_da_conta(ws, conta_id):
        raise ResourceNotFoundError("Não encontrado.")


def exigir_perfil_usuario(usuario: dict | None, perfil_minimo: str) -> dict:
    if not usuario:
        raise AuthenticationError("Entre na sua conta para continuar.", code=ErrorCode.AUTH_REQUIRED)
    if not perfil_autorizado(usuario.get("perfil"), perfil_minimo):
        raise AuthorizationError(
            f"Só {NOMES_PERFIS[perfil_minimo].lower()} ou acima pode fazer isso.",
            code=ErrorCode.AUTH_FORBIDDEN,
        )
    return usuario


def registrar_acesso_original(
    usuario: dict,
    ws: str,
    motivo_bruto,
    recurso: str,
    doc_id: int | None = None,
) -> None:
    """Só revisor ou administrador da empresa, com motivo. O registro é gravado antes de o original sair."""
    exigir_dono_workspace(ws, usuario["conta_id"])
    u = exigir_perfil_usuario(usuario, "revisor")
    motivo = motivo_bruto.strip()[:500] if isinstance(motivo_bruto, str) else ""
    if len(motivo) < 5:
        raise DomainValidationError("Escreva o motivo para ver os dados protegidos.")
    db.x(
        "INSERT INTO acessos(ws, doc_id, quando, motivo, usuario, login, recurso) VALUES(?,?,?,?,?,?,?)",
        (ws, doc_id, db.agora(), motivo, u["nome"], u["usuario"], recurso),
    )


def cats_protegidas(ws: str):
    return anonimizar.TODAS  # a cópia protegida esconde tudo, sem opção de desligar


def parse_json(valor, padrao):
    try:
        return json.loads(valor) if valor else padrao
    except Exception:
        return padrao


def conhecidos_do_doc(doc_id) -> list[dict]:
    """Dados já conhecidos do documento inteiro, para esconder também nas outras páginas dele."""
    d = originais.abrir("docs", db.q("SELECT * FROM docs WHERE id=?", (doc_id,), um=True)) if doc_id else None
    if not d:
        return []
    return originais.extras(d) + [
        e
        for p in originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
        for e in originais.extras(p)
    ]


def doc_publico(d: dict, cats, com_paginas: bool = False) -> dict:
    out = {
        k: d[k]
        for k in (
            "id", "envio_id", "tipo", "conf", "pag_ini", "pag_fim",
            "empresa", "status", "duvida", "motivo", "decisao", "criado_em",
        )
    }
    out["pessoa"] = anonimizar.etiqueta("nome") if d["pessoa"] else None
    out["cpf"] = anonimizar.etiqueta("cpf") if d["cpf"] else None
    out["sinais"] = parse_json(originais.mascarar_lista(d["sinais"]), [])
    out["candidatos"] = parse_json(d["candidatos"], [])
    out["subtipo"] = d.get("subtipo") or "nao_identificado"
    out["subtipo_rotulo"] = ROTULOS_SUBTIPOS.get(out["subtipo"], "Não identificado")
    out["subtipo_pontos"] = d.get("subtipo_pontos")
    out["subtipo_evidencias"] = parse_json(d.get("subtipo_evidencias"), [])
    out["subtipo_alternativas"] = parse_json(d.get("subtipo_alternativas"), [])
    out["subtipo_revisao"] = bool(d.get("subtipo_revisao", 1))
    out["subtipo_manual"] = bool(d.get("subtipo_manual"))
    out["dados"] = parse_json(d.get("dados"), None)
    if isinstance(out["dados"], dict) and isinstance(out["dados"].get("campos"), dict):
        out["dados"]["campos"] = originais.campos_visiveis(out["dados"]["campos"])  # registros antigos
    out["aviso"] = d.get("aviso")
    if com_paginas:
        out["paginas"] = db.q(
            "SELECT id, n, tipo, conf, inicio FROM paginas WHERE envio_id=? AND n BETWEEN ? AND ? ORDER BY n",
            (d["envio_id"], d["pag_ini"], d["pag_fim"]),
        )
    return out


def nota_publica(n: dict) -> dict:
    out = dict(n)
    out.pop("xml", None)
    out.pop("privado", None)
    out["cnpj_fmt"] = fmt_cnpj(n["cnpj_prestador"])
    return out


def fiscal_publico(d: dict, dados: dict) -> dict:
    return {**dados, **{k: d[k] for k in ("id", "envio_id", "nome_arquivo", "criado_em")}}


def documentos_da_conta(conta_id: str) -> int:
    return db.q(
        "SELECT COUNT(*) c FROM docs WHERE ws IN (SELECT id FROM workspaces WHERE conta_id=?)",
        (conta_id,),
        um=True,
    )["c"]


def verificar_limite_documentos(ws: str) -> None:
    """Até config.LIMITE_DOCUMENTOS documentos por conta, somando todos os workspaces dela."""
    conta = db.q("SELECT conta_id FROM workspaces WHERE id=?", (ws,), um=True)
    if conta and documentos_da_conta(conta["conta_id"]) >= config.LIMITE_DOCUMENTOS:
        limite = f"{config.LIMITE_DOCUMENTOS:,}".replace(",", ".")
        raise AuthorizationError(
            f"A conta chegou ao limite de {limite} documentos. "
            "Exclua documentos antigos ou fale com a gente para ampliar.",
            code=ErrorCode.ACCOUNT_DOCUMENT_LIMIT,
        )


def formatar_anexo(nome: str) -> str:
    """Content-Disposition compatível com acentos e caracteres UTF-8."""
    simples = re.sub(r"[^A-Za-z0-9._-]+", "_", nome)
    return f"attachment; filename=\"{simples}\"; filename*=UTF-8''{quote(nome)}"


def nome_arquivo_doc(d: dict) -> str:
    return re.sub(r"[^\w-]+", "-", f"{d['tipo']}-{d['empresa'] or 'doc'}-{d['id']}").strip("-")
