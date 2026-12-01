"""Serviço de geração de lotes sintéticos com gabarito e medição de acerto."""
from __future__ import annotations

import json

from .. import avaliacao, db, fiscal, pipeline
from ..core.errors import DomainValidationError
from .common import obter_workspace, verificar_limite_documentos
from .runtime import acordar_trabalhador


def lote_sintetico(
    ws: str,
    usuario: dict,
    origem: str,
    fornecedores: int = 4,
    digitalizar: bool = True,
) -> dict:
    """Gera contratos, aditivos e notas fictícios (com gabarito) e envia: PDF/TIFF + XMLs."""
    pasta = avaliacao.gerar_lote(fornecedores=fornecedores, notas=3, digitalizar=digitalizar)
    gab = json.loads((pasta / "ground_truth.json").read_text(encoding="utf-8"))
    nomes = {s["cnpj"]: s["razao_social"] for s in gab["suppliers"]}
    lote = pasta / "lotes" / "lote_misturado.pdf"
    if digitalizar:
        lote = avaliacao.digitalizar(lote, pasta / "lotes" / "lote_digitalizado.tif")
    arquivos = [(lote.name, lote.read_bytes())]
    for inv in gab["invoices"]:
        nome = nomes.get(inv["prestador_cnpj"], "Prestador sem contrato ME")
        arquivos.append((f"NFSe-{inv['numero']}-{inv['invoice_id']}.xml", fiscal.nfse_nacional_xml(inv, nome)))
    eid = pipeline.criar_envio(ws, arquivos, origem, usuario=usuario["usuario"], permitir_repetido=True)
    db.x(
        "UPDATE envios SET gabarito=?, nome=? WHERE id=?",
        (
            str(pasta / "ground_truth.json"),
            f"Lote fictício: {len(gab['invoices'])} XML de NFS-e + {'TIFF digitalizado' if digitalizar else 'PDF'} "
            f"de {gab['batch_total_pages']} páginas ({lote.stat().st_size / 1e6:.0f} MB)",
            eid,
        ),
    )
    acordar_trabalhador()
    return db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)


def enviar_exemplo(ws: str, usuario: dict) -> dict:
    obter_workspace(ws)
    verificar_limite_documentos(ws)
    return lote_sintetico(ws, usuario, "Lote de exemplo com gabarito", 7)


def nova_avaliacao(ws: str, usuario: dict, corpo: dict | None = None) -> dict:
    obter_workspace(ws)
    corpo = corpo or {}
    try:
        fornecedores = max(7, min(20, int(corpo.get("fornecedores", 8))))
    except (TypeError, ValueError):
        raise DomainValidationError("Informe o número de fornecedores (de 7 a 20).") from None
    return lote_sintetico(
        ws,
        usuario,
        "Avaliação com gabarito",
        fornecedores,
        bool(corpo.get("digitalizar", True)),
    )


def listar_avaliacoes(ws: str) -> list[dict]:
    out = []
    for e in db.q("SELECT * FROM envios WHERE ws=? AND gabarito IS NOT NULL ORDER BY id DESC", (ws,)):
        out.append({"envio": e, "resultado": avaliacao.medir_envio(e["id"])})
    return out
