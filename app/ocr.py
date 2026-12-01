"""Transforma cada página em imagem e lê o texto (camada de texto do PDF ou OCR local)."""
import io
import threading
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageOps

# Scans em alta resolução (ex.: A3 a 600 dpi) passam do limite padrão do Pillow (~89 MP) e seriam recusados.
Image.MAX_IMAGE_PIXELS = 400_000_000
_motor = None
_trava = threading.Lock()  # a fila e o "Ler de novo" podem pedir OCR ao mesmo tempo


def _ocr():
    global _motor
    if _motor is None:
        from rapidocr_onnxruntime import RapidOCR
        # Detector de texto em até 960 px no lado maior: ~40% mais rápido numa página A4 e a leitura
        # continua igual (medido no lote de teste). det_model_path=None contorna um defeito da biblioteca.
        _motor = RapidOCR(det_limit_side_len=960, det_limit_type="max", det_model_path=None)
    return _motor


def _reconhecer(origem) -> list[dict]:
    """Linhas lidas pelo OCR (texto, caixa e certeza), de cima para baixo."""
    with _trava:
        # Sem o classificador de giro do texto: as linhas de um documento escaneado já vêm na horizontal (mais rápido).
        resultado, _ = _ocr()(origem, use_cls=False)
    linhas = []
    for caixa, t, conf in resultado or []:
        xs = [p[0] for p in caixa]
        ys = [p[1] for p in caixa]
        linhas.append({"text": t, "box": [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))], "score": float(conf)})
    linhas.sort(key=lambda l: (round(l["box"][1] / 12), l["box"][0]))
    return linhas


def ler_imagem(im) -> list[dict]:
    """OCR de uma imagem já aberta (usado para conferir a imagem protegida antes de ir para a IA)."""
    import numpy as np
    return _reconhecer(np.array(im.convert("RGB")))


def aquecer():
    """Carrega o modelo de OCR antes do primeiro envio (economiza ~3 s na primeira página)."""
    import numpy as np
    from PIL import Image
    _reconhecer(np.array(Image.new("RGB", (64, 64), "white")))


def _pdf(caminho, conteudo):
    return fitz.open(stream=conteudo, filetype="pdf") if conteudo is not None else fitz.open(caminho)


def _imagem(caminho, conteudo):
    return Image.open(io.BytesIO(conteudo) if conteudo is not None else caminho)


def contar_paginas(caminho: str, conteudo: bytes | None = None) -> list[tuple[int, str]]:
    """Lista (índice, tipo) das páginas de um arquivo: pdf ou imagem (TIFF pode ter várias).
    conteudo: o arquivo já decifrado, na memória; sem ele, lê do caminho."""
    low = caminho.lower()
    if low.endswith(".pdf"):
        with _pdf(caminho, conteudo) as d:
            if d.needs_pass:
                raise ValueError("PDF protegido por senha")
            return [(i, "pdf") for i in range(d.page_count)]
    with _imagem(caminho, conteudo) as im:
        n = getattr(im, "n_frames", 1)
    return [(i, "img") for i in range(n)]


def _linhas_pdf(pagina, zoom):
    grupos = {}
    for x0, y0, x1, y1, palavra, b, ln, _ in pagina.get_text("words"):
        g = grupos.setdefault((b, ln), {"t": [], "box": [x0, y0, x1, y1]})
        g["t"].append(palavra)
        bx = g["box"]
        g["box"] = [min(bx[0], x0), min(bx[1], y0), max(bx[2], x1), max(bx[3], y1)]
    out = []
    for g in grupos.values():
        out.append({"text": " ".join(g["t"]), "box": [round(v * zoom) for v in g["box"]]})
    out.sort(key=lambda l: (l["box"][1], l["box"][0]))
    return out


def renderizar(caminho: str, indice: int, origem: str, saida_png, conteudo: bytes | None = None):
    """Gera o PNG da página e devolve (largura, altura, texto, linhas, fonte_do_texto).
    saida_png: um caminho ou um BytesIO. O processamento usa BytesIO: a página aberta nunca passa pelo disco."""
    texto, linhas = "", []
    if origem == "pdf":
        zoom = 2.0
        with _pdf(caminho, conteudo) as d:
            pg = d[indice]
            pix = pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            png = pix.tobytes("png")
            larg, alt = pix.width, pix.height
            texto = pg.get_text().strip()
            if len(texto) >= 25:
                linhas = _linhas_pdf(pg, zoom)
    else:
        with _imagem(caminho, conteudo) as im:
            if indice:
                im.seek(indice)
            im = ImageOps.exif_transpose(im).convert("RGB")
            # 1800 px no lado maior (~150 dpi num A4) basta para o OCR e é mais rápido que 300 dpi.
            if max(im.size) > 1800:
                im.thumbnail((1800, 1800))
            larg, alt = im.size
            buf = io.BytesIO()
            im.save(buf, "PNG")
            png = buf.getvalue()
    if isinstance(saida_png, io.BytesIO):
        saida_png.write(png)
    else:
        Path(saida_png).write_bytes(png)
    if len(texto) >= 25 and linhas:
        return larg, alt, texto, linhas, "pdf"
    linhas = _reconhecer(png)
    texto = "\n".join(l["text"] for l in linhas)
    return larg, alt, texto, linhas, "ocr"
