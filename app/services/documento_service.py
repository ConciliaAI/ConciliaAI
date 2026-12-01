"""Serviço de documentos, imagens mascaradas/reveladas, busca, PDF pesquisável e ZIP."""
from __future__ import annotations

import hmac
import io
import json
import re
import tempfile
import zipfile
from datetime import datetime, timedelta

import pymupdf as fitz
from PIL import Image

from .. import analise, anonimizar, arquivos as armazenamento, auth, cofre, conciliacao, config, db, originais
from ..core.errors import AuthorizationError, ErrorCode, ResourceNotFoundError
from .common import (
    REVELAR_MINUTOS,
    SEM_CACHE,
    cats_protegidas,
    conhecidos_do_doc,
    doc_publico,
    exigir_dono_workspace,
    exigir_perfil_usuario,
    formatar_anexo,
    nome_arquivo_doc,
    obter_doc,
    obter_workspace,
    parse_json,
    registrar_acesso_original,
)
from .revisao_service import limpar_extraidos
from .runtime import SEMAFORO_PESADO


def _jpeg(im, largura: int) -> bytes:
    im = im.convert("RGB")
    if largura:
        im.thumbnail((largura, largura * 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def obter_imagem_pagina(usuario: dict, pid: int, largura: int = 0, revelar: int = 0) -> tuple[bytes, dict]:
    p = db.q(
        "SELECT p.*, e.ws FROM paginas p JOIN envios e ON e.id=p.envio_id WHERE p.id=?",
        (pid,),
        um=True,
    )
    if not p:
        raise ResourceNotFoundError("Página ainda não processada")
    exigir_dono_workspace(p["ws"], usuario["conta_id"])
    if not p["img"]:
        raise ResourceNotFoundError("Página ainda não processada")
    img = armazenamento.local(p["img"])
    if not img:
        raise ResourceNotFoundError("A imagem desta página não está disponível (nem no disco nem no Storage).")
    if revelar:
        u = exigir_perfil_usuario(usuario, "revisor")
        desde = (datetime.now() - timedelta(minutes=REVELAR_MINUTOS)).strftime("%Y-%m-%d %H:%M:%S")
        if not p["doc_id"] or not db.q(
            "SELECT 1 FROM acessos WHERE recurso=? AND login=? AND quando>=?",
            (f"documento:{p['doc_id']}", u["usuario"], desde),
        ):
            raise AuthorizationError(
                "Para ver os dados protegidos, informe o motivo no documento.",
                code=ErrorCode.AUTH_FORBIDDEN,
            )
        return _jpeg(Image.open(io.BytesIO(armazenamento.ler(p["img"]))), largura), SEM_CACHE

    p = originais.abrir("paginas", p)
    conhecidos = originais.extras(p) + conhecidos_do_doc(p["doc_id"])
    marca = hmac.new(
        auth._segredo(),
        json.dumps(["v2", conhecidos], sort_keys=True).encode(),
        "sha256",
    ).hexdigest()[:16]
    cache = config.DADOS / "miniaturas" / f"{pid}_{largura}_{marca}.jpg"
    jpeg = None
    if cache.exists():
        try:
            jpeg = armazenamento.ler(cache)
        except cofre.ErroCofre:
            pass  # cópia estragada: é refeita a partir da página
    if not jpeg:
        jpeg = _jpeg(
            anonimizar.mascarar_imagem(
                io.BytesIO(armazenamento.ler(p["img"])),
                parse_json(p["linhas"], []),
                anonimizar.TODAS,
                conhecidos,
            ),
            largura,
        )
        cache.parent.mkdir(exist_ok=True)
        armazenamento.gravar(cache, jpeg)
    return jpeg, {"Cache-Control": "private, max-age=300"}


def listar_documentos(ws: str) -> list[dict]:
    cats = cats_protegidas(ws)
    limiar = int(db.get_config(ws)["limiar"])
    out = []
    for d in db.q("SELECT * FROM docs WHERE ws=? ORDER BY id DESC", (ws,)):
        doc = doc_publico(d, cats, com_paginas=True)
        doc["limiar"] = limiar
        doc["total_paginas"] = len(doc["paginas"])
        out.append(doc)
    return out


def detalhar_documento(did: int) -> dict:
    d = obter_doc(did)
    cats = cats_protegidas(d["ws"])
    out = doc_publico(d, cats, com_paginas=True)
    out["texto"] = originais.texto_visivel(d["envio_id"], d["pag_ini"], d["pag_fim"])
    out["protegidos"] = out["texto"].count("⟦")
    out["limiar"] = int(db.get_config(d["ws"])["limiar"])
    out["fracas"] = [
        {"n": p["n"], "conf": p["conf"], "sinais": parse_json(p["sinais"], [])}
        for p in db.q(
            "SELECT n, conf, sinais FROM paginas WHERE envio_id=? AND n BETWEEN ? AND ? AND conf < ? ORDER BY conf",
            (d["envio_id"], d["pag_ini"], d["pag_fim"], out["limiar"]),
        )
    ][:4]
    return out


def excluir_documento(usuario: dict, did: int) -> dict:
    u = exigir_perfil_usuario(usuario, "revisor")

    def _excluir(_conn):
        d = obter_doc(did)
        pags = db.q(
            "SELECT id, img FROM paginas WHERE envio_id=? AND n BETWEEN ? AND ?",
            (d["envio_id"], d["pag_ini"], d["pag_fim"]),
        )
        caminhos = []
        for p in pags:
            if p["img"]:
                caminhos.append(p["img"])
            caminhos += list((config.DADOS / "miniaturas").glob(f"{p['id']}_*.jpg"))
        db.x(
            """UPDATE paginas SET status='excluida', img=NULL, texto=NULL, linhas=NULL, sensiveis=NULL, pessoa=NULL,
               cpf=NULL, sinais=NULL, privado=NULL, doc_id=NULL WHERE envio_id=? AND n BETWEEN ? AND ?""",
            (d["envio_id"], d["pag_ini"], d["pag_fim"]),
        )
        limpar_extraidos(did)
        db.x("DELETE FROM busca WHERE doc_id=?", (did,))
        db.x("DELETE FROM docs WHERE id=?", (did,))
        db.trilha(
            d["ws"],
            u["nome"],
            f"excluiu o documento #{did} ({d['tipo']}, envio #{d['envio_id']}, páginas {d['pag_ini']}–{d['pag_fim']})",
        )
        db.evento(
            d["envio_id"],
            f"{u['nome']} excluiu o documento {d['tipo']} (páginas {d['pag_ini']}–{d['pag_fim']}).",
        )
        return d, caminhos

    d, caminhos = db.transacao(_excluir)
    if caminhos:
        armazenamento.apagar(caminhos)
    conciliacao.conciliar(d["ws"])
    return {
        "ok": True,
        "msg": f"{d['tipo']} excluído (páginas {d['pag_ini']}–{d['pag_fim']} do envio #{d['envio_id']}).",
    }


def revelar_documento(usuario: dict, did: int, motivo) -> dict:
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    if not d:
        raise ResourceNotFoundError("Não encontrado.")
    registrar_acesso_original(usuario, d["ws"], motivo, f"documento:{did}", did)
    d = originais.abrir("docs", d)
    pags = originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"])
    return {
        "texto": "\n\n".join(p["texto"] or "" for p in pags),
        "cpf": d["cpf"],
        "pessoa": d["pessoa"],
        "minutos": REVELAR_MINUTOS,
    }


def _pdf_doc(d: dict) -> bytes:
    """PDF do documento: imagem de cada página com texto do OCR por baixo (pesquisável), dados protegidos escondidos."""
    cats = cats_protegidas(d["ws"])
    conhecidos = conhecidos_do_doc(d["id"])
    saida = fitz.open()
    for p in originais.paginas(d["envio_id"], d["pag_ini"], d["pag_fim"]):
        png = armazenamento.ler(p["img"]) if p["img"] else None
        if not png:
            continue
        linhas = parse_json(p["linhas"], [])
        im = anonimizar.mascarar_imagem(io.BytesIO(png), linhas, cats, conhecidos)
        s = 0.5
        largura, altura = im.width, im.height
        foto = im.convert("RGB")
        if max(foto.size) > 1400:
            foto.thumbnail((1400, 1400))
        buf = io.BytesIO()
        foto.save(buf, "JPEG", quality=72, optimize=True)
        pg = saida.new_page(width=largura * s, height=altura * s)
        pg.insert_image(pg.rect, stream=buf.getvalue())
        for ln, t in zip(linhas, anonimizar.mascarar_linhas(linhas, cats, conhecidos)):
            x0, y0, x1, y1 = ln["box"]
            tam = max(4, (y1 - y0) * s * 0.75)
            try:
                pg.insert_text((x0 * s, y1 * s - 1), t, fontsize=tam, render_mode=3)
            except Exception:
                pass
    return saida.tobytes()


def gerar_pdf_documento(did: int) -> tuple[bytes, str]:
    d = obter_doc(did)
    return _pdf_doc(d), formatar_anexo(f"{nome_arquivo_doc(d)}.pdf")


def abrir_zip_documentos(ws: str) -> tuple[tempfile.SpooledTemporaryFile, str]:
    w = obter_workspace(ws)
    spooled = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    try:
        with SEMAFORO_PESADO:
            with zipfile.ZipFile(spooled, "w", zipfile.ZIP_DEFLATED) as z:
                for d in db.q("SELECT * FROM docs WHERE ws=? AND status='confirmado' ORDER BY tipo, id", (ws,)):
                    pasta = re.sub(r"[^\w ()-]+", "", d["tipo"]).strip() or "Outros"
                    z.writestr(f"{pasta}/{nome_arquivo_doc(d)}.pdf", _pdf_doc(d))
        spooled.seek(0)
        return spooled, f"concilia-{w['id']}-documentos.zip"
    except Exception:
        spooled.close()
        raise


def gerar_zip_documentos(ws: str) -> tuple[bytes, str]:
    arquivo, nome = abrir_zip_documentos(ws)
    try:
        return arquivo.read(), nome
    finally:
        arquivo.close()


def destacar_trecho(texto: str, termos: list[str]) -> str:
    """Marca com [[ ]] as palavras que começam por um dos termos buscados (a tela troca por <mark>)."""

    def marcar(m):
        palavra = m.group(0)
        return f"[[{palavra}]]" if any(analise.norm(palavra).startswith(t) for t in termos) else palavra

    return re.sub(r"\w+", marcar, texto)


def buscar_documentos(ws: str, q: str) -> list[dict]:
    termos = re.findall(r"\w+", analise.norm(q))
    if not termos:
        return []
    cats = cats_protegidas(ws)
    try:
        linhas = db.buscar_texto(ws, termos)
    except Exception:
        return []
    out = []
    for r in linhas:
        d = db.q("SELECT * FROM docs WHERE id=?", (r["doc_id"],), um=True)
        if not d:
            continue
        item = doc_publico(d, cats)
        item["trecho"] = destacar_trecho(originais.mascarar(r["trecho"], conhecidos_do_doc(d["id"])) or "", termos)
        out.append(item)
    return out
