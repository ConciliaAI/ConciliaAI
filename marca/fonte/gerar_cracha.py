"""Gera os arquivos do crachá a partir de cracha.html.

Uso:  py marca/fonte/gerar_cracha.py

Saída em marca/cracha/:
  - cracha-frente.png, cracha-verso.png, fita.png, visao-geral.png  (para ver e aprovar)
  - *_impressao_texto-em-curvas.pdf  (para a gráfica: tamanho real, 3 mm de sangria, texto em curvas)
  - "Concilia AI - Cracha e cordao_..." com as três peças num PDF só (pág. 1 frente, 2 verso, 3 fita)

Precisa do Microsoft Edge instalado e de internet (as fontes vêm do Google Fonts), e de pymupdf.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

AQUI = Path(__file__).resolve().parent
SAIDA = AQUI.parent / "cracha"
HTML = (AQUI / "cracha.html").as_uri()
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
MM = 72 / 25.4
# Tamanho final de cada peça, já com 3 mm de sangria em volta
TAMANHOS = {"frente": (60, 91.6), "verso": (60, 91.6), "fita": (406, 26)}
NOMES = {"frente": "cracha-frente", "verso": "cracha-verso", "fita": "fita-cordao"}
UNICO = "Concilia AI - Cracha e cordao_impressao_texto-em-curvas.pdf"


def edge(perfil, *args):
    base = [EDGE, "--headless", "--disable-gpu", "--hide-scrollbars",
            f"--user-data-dir={perfil}", "--virtual-time-budget=8000"]
    subprocess.run(base + list(args), check=True, capture_output=True)


def pdf_em_curvas(origem: Path, destino: Path, largura_mm: float, altura_mm: float):
    pagina = pymupdf.open(origem)[0]
    # O SVG do MuPDF desenha cada letra como caminho; reabrindo o SVG temos um PDF sem fontes
    svg = pagina.get_svg_image(text_as_path=True)
    pdf = pymupdf.open("pdf", pymupdf.open(stream=svg.encode(), filetype="svg").convert_to_pdf())
    p = pdf[0]
    # O Edge imprime com 1 mm de folga; corta no tamanho exato a partir do canto de cima
    # (o mediabox conta y de baixo para cima)
    H = p.mediabox.height
    p.set_mediabox(pymupdf.Rect(0, H - altura_mm * MM, largura_mm * MM, H))
    assert not p.get_fonts(), f"{destino.name} ainda tem fonte embutida"
    pdf.set_metadata({"title": destino.stem, "author": "Concilia AI"})
    pdf.save(destino, garbage=4, deflate=True)


def main():
    SAIDA.mkdir(exist_ok=True)
    perfil = tempfile.mkdtemp(prefix="edge-cracha-")
    tmp = Path(tempfile.mkdtemp(prefix="cracha-pdf-"))
    try:
        for face, (w, h) in TAMANHOS.items():
            bruto = tmp / f"{face}.pdf"
            edge(perfil, "--no-pdf-header-footer", f"--print-to-pdf={bruto}", f"{HTML}?print={face}")
            destino = SAIDA / f"{NOMES[face]}_impressao_texto-em-curvas.pdf"
            pdf_em_curvas(bruto, destino, w, h)
            print("ok", destino.name)
        # Os três num arquivo só, uma página para cada peça (frente, verso, fita)
        junto = pymupdf.open()
        for face in TAMANHOS:
            junto.insert_pdf(pymupdf.open(SAIDA / f"{NOMES[face]}_impressao_texto-em-curvas.pdf"))
        junto.set_metadata({"title": "Concilia AI - Crachá e cordão", "author": "Concilia AI"})
        junto.save(SAIDA / UNICO, garbage=4, deflate=True)
        print("ok", UNICO)
        for face, tela in [("frente", "540,856"), ("verso", "540,856"), ("fita", "1500,200")]:
            nome = "fita" if face == "fita" else NOMES[face]
            edge(perfil, "--force-device-scale-factor=2", f"--window-size={tela}",
                 f"--screenshot={SAIDA / (nome + '.png')}", f"{HTML}?face={face}")
        edge(perfil, "--window-size=1320,1240", f"--screenshot={SAIDA / 'visao-geral.png'}", HTML)
        print("ok PNGs")
    finally:
        shutil.rmtree(perfil, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
