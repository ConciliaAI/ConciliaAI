"""Gera DANFEs fictícias extras (NF-e modelo 55, sem valor fiscal) para o teste dos jurados.

Saída: casos-de-teste/danfes-extras/ConciliaAI_5_DANFEs_Extras.pdf (só imagem, como sai do scanner)
       e um PDF por nota em casos-de-teste/danfes-extras/.

Uso (Windows): .venv\\Scripts\\python.exe ferramentas\\gerar_danfes_extras.py
"""
import io
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf as fitz  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

SAIDA = Path(__file__).resolve().parent.parent / "casos-de-teste" / "danfes-extras"


def cnpj(base12: str) -> str:
    def dv(n):
        pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(n):]
        r = sum(int(a) * b for a, b in zip(n, pesos)) % 11
        return "0" if r < 2 else str(11 - r)
    d1 = dv(base12)
    d2 = dv(base12 + d1)
    c = base12 + d1 + d2
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


NOTAS = [
    dict(num="000241", emit="Delta Suprimentos Industriais Ltda", emit_end="Rua dos Torneiros, 88 - Distrito Industrial",
         emit_cid="Caruaru - PE - CEP 55.012-000", emit_cnpj=cnpj("112233440001"), emit_ie="0451.223-90",
         dest="Atlântica Facilities S.A.", dest_cnpj=cnpj("223344550001"), dest_end="Av. Boa Viagem, 3400",
         dest_cid="Recife", uf="PE", emissao="03/11/2026", saida="03/11/2026",
         itens=[("D1001", "Luva nitrílica caixa c/100", 40, 32.50), ("D1002", "Óculos de proteção incolor", 60, 14.90),
                ("D1003", "Protetor auricular plug", 200, 2.35)],
         obs="Nota de controle: todos os valores conferem (sem divergência).", divergencia=None),
    dict(num="000242", emit="Garanhuns Tech Peças Ltda", emit_end="Av. Rui Barbosa, 1200",
         emit_cid="Garanhuns - PE - CEP 55.295-000", emit_cnpj=cnpj("334455660001"), emit_ie="0612.448-11",
         dest="Atlântica Facilities S.A.", dest_cnpj=cnpj("223344550001"), dest_end="Av. Boa Viagem, 3400",
         dest_cid="Recife", uf="PE", emissao="05/11/2026", saida="05/11/2026",
         itens=[("G2001", "Notebook 14 pol. i5 16GB", 3, 4290.00), ("G2002", "Monitor 24 pol. IPS", 3, 899.00)],
         obs="Divergência simulada: preço total do item 2 não bate com qtde x preço unitário.",
         divergencia="item_errado"),
    dict(num="000243", emit="Planalto Limpeza e Higiene Ltda", emit_end="Rua Dom Pedro II, 455",
         emit_cid="Arcoverde - PE - CEP 56.506-000", emit_cnpj=cnpj("445566770001"), emit_ie="0733.119-02",
         dest="Atlântica Facilities S.A.", dest_cnpj=cnpj("223344550001"), dest_end="Av. Boa Viagem, 3400",
         dest_cid="Recife", uf="PE", emissao="07/11/2026", saida="07/11/2026",
         itens=[("L3001", "Detergente neutro 5L", 30, 28.90), ("L3002", "Papel toalha interfolha cx", 25, 64.00),
                ("L3003", "Saco de lixo 100L pct c/100", 20, 41.50)],
         obs="Divergência simulada: soma das parcelas (faturas) diferente do total da nota.",
         divergencia="faturas"),
    dict(num="000244", emit="Agreste Ferragens e Ferramentas Ltda", emit_end="Rua Frei Caneca, 77",
         emit_cid="Caruaru - PE - CEP 55.010-200", emit_cnpj="55.667.788/0001-00", emit_ie="0844.552-77",
         dest="Atlântica Facilities S.A.", dest_cnpj=cnpj("223344550001"), dest_end="Av. Boa Viagem, 3400",
         dest_cid="Recife", uf="PE", emissao="10/11/2026", saida="10/11/2026",
         itens=[("F4001", "Furadeira de impacto 650W", 4, 289.00), ("F4002", "Jogo de chaves combinadas 12pç", 6, 159.90)],
         obs="Divergência simulada: CNPJ do emitente com dígito verificador inválido.",
         divergencia="cnpj"),
    dict(num="000245", emit="Sertão Elétrica Comercial Ltda", emit_end="Av. Agamenon Magalhães, 2010",
         emit_cid="Garanhuns - PE - CEP 55.293-000", emit_cnpj=cnpj("667788990001"), emit_ie="0955.660-34",
         dest="Atlântica Facilities S.A.", dest_cnpj=cnpj("223344550001"), dest_end="Av. Boa Viagem, 3400",
         dest_cid="Recife", uf="PE", emissao="12/11/2026", saida="09/11/2026",
         itens=[("E5001", "Cabo flexível 2,5mm rolo 100m", 8, 219.00), ("E5002", "Disjuntor DIN 32A", 25, 18.40),
                ("E5003", "Tomada 2P+T 10A", 60, 9.80)],
         obs="Divergência simulada: data de saída anterior à data de emissão; 1ª parcela vence antes da emissão.",
         divergencia="datas"),
]


def caixa(c, x, y, w, h, rotulo, valor, tam=9, negrito=False, direita=False):
    c.rect(x, y, w, h)
    c.setFont("Helvetica", 6)
    c.drawString(x + 2, y + h - 7, rotulo)
    c.setFont("Helvetica-Bold" if negrito else "Helvetica", tam)
    if direita:
        c.drawRightString(x + w - 3, y + 3, valor)
    else:
        c.drawString(x + 3, y + 3, valor)


def desenhar(n: dict, ordem: int, total: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    m = 22
    lw = W - 2 * m
    y = H - m
    c.setLineWidth(0.6)

    # canhoto
    c.rect(m, y - 34, lw - 90, 34)
    c.setFont("Helvetica", 7)
    c.drawString(m + 3, y - 10, f"RECEBEMOS DE {n['emit']} OS PRODUTOS CONSTANTES DA NOTA FISCAL INDICADA AO LADO")
    c.drawString(m + 3, y - 24, "Data de recebimento ____/____/______     Identificação e assinatura do recebedor")
    c.rect(W - m - 86, y - 34, 86, 34)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(W - m - 43, y - 12, "NF-e")
    c.drawCentredString(W - m - 43, y - 24, f"Nº {n['num']}")
    c.setFont("Helvetica", 7)
    c.drawCentredString(W - m - 43, y - 32, "Série 1")
    y -= 44
    c.setDash(2, 2)
    c.line(m, y, W - m, y)
    c.setDash()
    y -= 8

    # cabeçalho
    hh = 92
    c.rect(m, y - hh, 200, hh)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(m + 6, y - 16, n["emit"][:30])
    c.drawString(m + 6, y - 28, n["emit"][30:])
    c.setFont("Helvetica", 7)
    c.drawString(m + 6, y - 44, n["emit_end"])
    c.drawString(m + 6, y - 54, n["emit_cid"])
    c.drawString(m + 6, y - 64, "Fone: (81) 3000-0000")
    c.rect(m + 200, y - hh, 110, hh)
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(m + 255, y - 16, "DANFE")
    c.setFont("Helvetica", 7)
    c.drawCentredString(m + 255, y - 27, "Documento Auxiliar da")
    c.drawCentredString(m + 255, y - 36, "Nota Fiscal Eletrônica")
    c.drawString(m + 206, y - 50, "1-Entrada   2-Saída   [ 2 ]")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(m + 206, y - 66, f"Nº {n['num']}")
    c.setFont("Helvetica", 7)
    c.drawString(m + 206, y - 77, "SÉRIE: 1")
    c.drawString(m + 206, y - 86, "Página: 1 de 1")
    c.rect(m + 310, y - hh, lw - 310, hh)
    c.setFont("Helvetica", 7)
    c.drawString(m + 314, y - 9, "Controle do Fisco")
    rng = random.Random(n["num"])
    bx = m + 320
    while bx < W - m - 12:
        bw = rng.choice([0.8, 1.2, 2.0])
        c.rect(bx, y - 55, bw, 38, fill=1, stroke=0)
        bx += bw + rng.choice([0.8, 1.4, 2.2])
    chave = "26" + "1111" + n["emit_cnpj"].replace(".", "").replace("/", "").replace("-", "") + "55001" + n["num"].rjust(9, "0") + "1" + "12345678"
    chave = chave[:44].ljust(44, "0")
    c.drawString(m + 314, y - 66, "Chave de Acesso")
    c.setFont("Helvetica", 8)
    c.drawString(m + 314, y - 78, " ".join(chave[i:i + 4] for i in range(0, 44, 4)))
    y -= hh

    caixa(c, m, y - 20, 300, 20, "Natureza da operação", "Venda de mercadorias")
    c.rect(m + 300, y - 20, lw - 300, 20)
    c.setFont("Helvetica", 6)
    c.drawString(m + 302, y - 7, "Número de protocolo de autorização de uso da NF-e")
    c.setFillColorRGB(0.8, 0, 0)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(m + 303, y - 17, "DOCUMENTO SEM VALOR FISCAL")
    c.setFillColorRGB(0, 0, 0)
    y -= 20
    caixa(c, m, y - 20, 110, 20, "Inscrição Estadual", n["emit_ie"])
    caixa(c, m + 110, y - 20, 120, 20, "CNPJ", n["emit_cnpj"])
    caixa(c, m + 230, y - 20, lw - 230, 20, "Chave de acesso da NF-e - consulta no site: www.nfe.fazenda.gov.br",
          ".".join(chave[i:i + 4] for i in range(0, 44, 4)), tam=8)
    y -= 30

    def titulo(t):
        nonlocal y
        c.setFont("Helvetica-Bold", 10)
        c.drawString(m, y - 10, t)
        y -= 14

    itens = [(cod, d, q, p, round(q * p, 2)) for cod, d, q, p in n["itens"]]
    if n["divergencia"] == "item_errado":
        cod, d, q, p, t = itens[1]
        itens[1] = (cod, d, q, p, round(t + 300.00, 2))
    prod = round(sum(i[4] for i in itens), 2)
    if n["divergencia"] == "item_errado":
        prod = round(sum(q * p for _, _, q, p in n["itens"]), 2)  # total usa o certo; o item mostra o errado
    icms = round(prod * 0.18, 2)
    total = prod

    titulo("Destinatário/Remetente")
    caixa(c, m, y - 20, 300, 20, "Nome / Razão Social", n["dest"])
    caixa(c, m + 300, y - 20, 130, 20, "CNPJ", n["dest_cnpj"])
    caixa(c, m + 430, y - 20, lw - 430, 20, "Data emissão", n["emissao"])
    y -= 20
    caixa(c, m, y - 20, 300, 20, "Endereço", n["dest_end"])
    caixa(c, m + 300, y - 20, 130, 20, "Bairro", "Boa Viagem")
    caixa(c, m + 430, y - 20, lw - 430, 20, "Data saída", n["saida"])
    y -= 20
    caixa(c, m, y - 20, 300, 20, "Município", n["dest_cid"])
    caixa(c, m + 300, y - 20, 130, 20, "UF", n["uf"])
    caixa(c, m + 430, y - 20, lw - 430, 20, "Hora saída", "10:15")
    y -= 26

    titulo("Faturas")
    parc = [round(total / 3, 2)] * 2
    parc.append(round(total - sum(parc), 2))
    if n["divergencia"] == "faturas":
        parc[2] = round(parc[2] - 250.00, 2)
    dia, mes, ano = n["emissao"].split("/")
    venc = [f"{dia}/{int(mes) + k:02d}/{ano}" if int(mes) + k <= 12 else f"{dia}/{int(mes) + k - 12:02d}/{int(ano) + 1}"
            for k in (1, 2, 3)]
    if n["divergencia"] == "datas":
        venc[0] = "01/11/2026"
    cw = lw / 3
    for k in range(3):
        caixa(c, m + k * cw, y - 20, cw, 20, "Número / Vencimento / Valor",
              f"{n['num']}/{k + 1}   {venc[k]}   R$ {brl(parc[k])}", tam=8)
    y -= 26

    titulo("Cálculo do imposto")
    q = lw / 4
    caixa(c, m, y - 20, q, 20, "Base de cálculo do ICMS", brl(prod), direita=True)
    caixa(c, m + q, y - 20, q, 20, "Valor do ICMS", brl(icms), direita=True)
    caixa(c, m + 2 * q, y - 20, q, 20, "Valor do IPI", "0,00", direita=True)
    caixa(c, m + 3 * q, y - 20, q, 20, "Valor total dos produtos", brl(prod), direita=True)
    y -= 20
    caixa(c, m, y - 20, q, 20, "Valor do frete", "0,00", direita=True)
    caixa(c, m + q, y - 20, q, 20, "Valor do seguro", "0,00", direita=True)
    caixa(c, m + 2 * q, y - 20, q, 20, "Desconto", "0,00", direita=True)
    caixa(c, m + 3 * q, y - 20, q, 20, "Valor total da nota", brl(total), negrito=True, direita=True)
    y -= 26

    titulo("Transportador/Volumes transportados")
    caixa(c, m, y - 20, 300, 20, "Nome", "Transportes Vale do Ipojuca Ltda")
    caixa(c, m + 300, y - 20, 120, 20, "Frete por conta", "0-Emitente")
    caixa(c, m + 420, y - 20, lw - 420, 20, "CNPJ/CPF", cnpj("778899000001"))
    y -= 26

    titulo("Itens da nota fiscal")
    cols = [("Código", 45), ("Descrição do produto/serviço", 175), ("NCM/SH", 50), ("CFOP", 32), ("UN", 22),
            ("Qtde", 32), ("Preço un", 55), ("Preço total", 60), ("% ICMS", 40)]
    x = m
    for nome, w in cols:
        caixa(c, x, y - 14, w, 14, "", nome, tam=7, negrito=True)
        x += w
    y -= 14
    for cod, d, qt, p, t in itens:
        vals = [cod, d, "84719012", "5.102", "UN", str(qt), brl(p), brl(t), "18,00"]
        x = m
        for (nome, w), v in zip(cols, vals):
            c.rect(x, y - 14, w, 14)
            c.setFont("Helvetica", 7)
            if nome in ("Qtde", "Preço un", "Preço total", "% ICMS"):
                c.drawRightString(x + w - 3, y - 10, v)
            else:
                c.drawString(x + 3, y - 10, v[:42])
            x += w
        y -= 14
    y -= 10

    titulo("Dados adicionais")
    c.rect(m, y - 60, lw * 0.6, 60)
    c.rect(m + lw * 0.6, y - 60, lw * 0.4, 60)
    c.setFont("Helvetica", 6)
    c.drawString(m + 2, y - 7, "Observações")
    c.drawString(m + lw * 0.6 + 2, y - 7, "Reservado ao fisco")
    c.setFont("Helvetica", 7.5)
    linhas = [n["obs"][i:i + 70] for i in range(0, len(n["obs"]), 70)] + ["Pedido de compra: PC-2026-" + n["num"][-3:] + ".",
                                                                         "Condição de pagamento: 3 parcelas."]
    for k, ln in enumerate(linhas):
        c.drawString(m + 4, y - 18 - k * 10, ln)
    y -= 70

    c.setFont("Helvetica", 6)
    c.drawString(m, m + 4, "Obtenha o arquivo digital em http://www.nfe.fazenda.gov.br/portal")
    c.setFillColorRGB(0.8, 0, 0)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(W / 2, m + 10, "AMBIENTE DE HOMOLOGAÇÃO — DOCUMENTO DEMONSTRATIVO SEM VALOR FISCAL")
    c.drawCentredString(W / 2, m + 1, f"NOTA EXTRA {ordem} DE {total_n(total)} — TESTE DO JURADO")
    c.setFillColorRGB(0, 0, 0)
    c.showPage()
    c.save()
    return buf.getvalue()


def total_n(_):
    return len(NOTAS)


def escanear(pdf_bytes: list[bytes], destino: Path, semente: int):
    rng = random.Random(semente)
    out = fitz.open()
    for b in pdf_bytes:
        pg = fitz.open(stream=b, filetype="pdf")[0]
        pix = pg.get_pixmap(matrix=fitz.Matrix(2, 2), colorspace=fitz.csRGB)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        im = im.rotate(rng.choice([-0.7, 0.4, 0.9]), fillcolor=(255, 255, 255)).filter(ImageFilter.GaussianBlur(0.35))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
        nova = out.new_page(width=pg.rect.width, height=pg.rect.height)
        nova.insert_image(nova.rect, stream=buf.getvalue())
    out.save(destino, deflate=True)


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    paginas = []
    for i, n in enumerate(NOTAS, 1):
        b = desenhar(n, i, len(NOTAS))
        paginas.append(b)
        escanear([b], SAIDA / f"DANFE_{n['num']}.pdf", semente=i)
    escanear(paginas, SAIDA / "ConciliaAI_5_DANFEs_Extras.pdf", semente=99)
    for f in sorted(SAIDA.iterdir()):
        print(f.name, f.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
