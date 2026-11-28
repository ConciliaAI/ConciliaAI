"""Gera 300 DANFEs fictícias (NF-e modelo 55, ambiente de homologação, SEM VALOR FISCAL) para testar o Concilia AI.

Layout no padrão do DANFE retrato: cabeçalho com logo, chave de acesso com DV válido, destinatário,
faturas, cálculo do imposto, transportador/volumes, itens com tributos, ISSQN e dados adicionais.
Cerca de 25% das notas trazem uma divergência proposital; o gabarito sai em gabarito.csv.

Saída: casos-de-teste/danfes-300/DANFE_<numero>.pdf, gabarito.csv e ConciliaAI_300_DANFEs.pdf (todas juntas).

Uso (Windows): .venv\\Scripts\\python.exe ferramentas\\gerar_300_danfes.py
"""
import csv
import io
import random
from datetime import date, timedelta
from pathlib import Path

import pymupdf as fitz
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

SAIDA = Path(__file__).resolve().parent.parent / "casos-de-teste" / "danfes-300"
TOTAL = 300
rng = random.Random(2026)


# ---------------------------------------------------------------- utilidades
def dv_cnpj(n: str) -> str:
    pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(n):]
    r = sum(int(a) * b for a, b in zip(n, pesos)) % 11
    return "0" if r < 2 else str(11 - r)


def novo_cnpj(valido=True) -> str:
    base = "".join(str(rng.randint(0, 9)) for _ in range(8)) + "0001"
    d1 = dv_cnpj(base)
    d2 = dv_cnpj(base + d1)
    c = base + d1 + d2
    if not valido:
        c = c[:12] + str((int(c[12]) + rng.randint(1, 8)) % 10) + c[13]
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def so_dig(s: str) -> str:
    return "".join(ch for ch in s if ch.isdigit())


def dv_chave(c43: str) -> str:
    soma, p = 0, 2
    for ch in reversed(c43):
        soma += int(ch) * p
        p = 2 if p == 9 else p + 1
    r = soma % 11
    return "0" if r < 2 else str(11 - r)


def brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def qtd(v: float) -> str:
    return brl(v) if v != int(v) else str(int(v))


def d(dt: date) -> str:
    return dt.strftime("%d/%m/%Y")


def add_mes(dt: date, k: int) -> date:
    m = dt.month - 1 + k
    a = dt.year + m // 12
    m = m % 12 + 1
    dia = min(dt.day, 28)
    return date(a, m, dia)


# ---------------------------------------------------------------- cadastros fictícios
UF_COD = {"CE": "23", "PE": "26", "BA": "29", "PB": "25", "RN": "24", "AL": "27", "SE": "28", "PI": "22",
          "MA": "21", "SP": "35", "MG": "31", "GO": "52", "PR": "41"}
CIDADES = {
    "CE": [("Fortaleza", "60", "85"), ("Juazeiro do Norte", "63", "88"), ("Sobral", "62", "88"), ("Maracanaú", "61", "85")],
    "PE": [("Recife", "50", "81"), ("Caruaru", "55", "81"), ("Petrolina", "56", "87"), ("Garanhuns", "55", "87")],
    "BA": [("Salvador", "40", "71"), ("Feira de Santana", "44", "75"), ("Vitória da Conquista", "45", "77")],
    "PB": [("João Pessoa", "58", "83"), ("Campina Grande", "58", "83")],
    "RN": [("Natal", "59", "84"), ("Mossoró", "59", "84")],
    "AL": [("Maceió", "57", "82"), ("Arapiraca", "57", "82")],
    "SE": [("Aracaju", "49", "79")],
    "PI": [("Teresina", "64", "86")],
    "MA": [("São Luís", "65", "98"), ("Imperatriz", "65", "99")],
    "SP": [("São Paulo", "01", "11"), ("Campinas", "13", "19"), ("Guarulhos", "07", "11")],
    "MG": [("Belo Horizonte", "30", "31"), ("Uberlândia", "38", "34")],
    "GO": [("Goiânia", "74", "62")],
    "PR": [("Curitiba", "80", "41"), ("Londrina", "86", "43")],
}
RUAS = ["Av. das Indústrias", "Rua do Comércio", "Av. Santos Dumont", "Rua Barão do Rio Branco", "Av. Washington Soares",
        "Rua Sete de Setembro", "Av. Presidente Kennedy", "Rua Floriano Peixoto", "Av. Agamenon Magalhães",
        "Rua Marechal Deodoro", "Av. Tancredo Neves", "Rua José de Alencar", "Av. Bezerra de Menezes",
        "Rua São José", "Av. Getúlio Vargas", "Rod. BR-116, Km", "Rua das Flores", "Av. Brasil", "Rua Pedro II"]
BAIRROS = ["Centro", "Distrito Industrial", "Aldeota", "Boa Viagem", "Comércio", "Jardim América", "Industrial",
           "Parque Novo Mundo", "Cidade Nova", "São Cristóvão", "Messejana", "Pituba", "Tambaú"]
PREFIXOS = ["Alfa", "Nordeste", "Atlântica", "Sertão", "Vale", "Horizonte", "Litoral", "Mandacaru", "Cariri", "Planalto",
            "Serra Azul", "Rio Branco", "Aurora", "Delta", "Primus", "Unifort", "Brasilis", "Agreste", "Jangada",
            "Sol Nascente", "Monte Sião", "Ibiapaba", "Potiguar", "Borborema", "Maré Alta", "Pajeú", "Canindé"]
TIPOS_EMIT = {
    "informatica": ["Distribuidora de Informática", "Tecnologia e Redes", "Tech Distribuidora", "Informática Comercial"],
    "limpeza": ["Limpeza e Higiene", "Produtos de Limpeza", "Higiene Profissional"],
    "eletrica": ["Materiais Elétricos", "Elétrica Comercial", "Iluminação e Elétrica"],
    "escritorio": ["Papelaria e Escritório", "Suprimentos de Escritório", "Office Supply"],
    "epi": ["EPI e Segurança do Trabalho", "Equipamentos de Proteção", "Segurança Industrial"],
    "alimentos": ["Alimentos", "Distribuidora de Alimentos", "Atacado de Alimentos"],
    "ferragens": ["Ferragens e Ferramentas", "Materiais de Construção", "Ferramentas Industriais"],
    "moveis": ["Móveis Corporativos", "Mobiliário de Escritório"],
}
SUFIXOS = ["Ltda", "Ltda", "Ltda", "Eireli", "S.A.", "Ltda ME", "Comércio Ltda"]
# (código, descrição, NCM, unidade, preço base)
CATALOGO = {
    "informatica": [("Cabo de rede CAT6 UTP (caixa 305 m)", "85444900", "CX", 1200), ("Roteador gigabit dual band", "85176241", "UN", 420),
                    ("Switch 24 portas 10/100/1000", "85176232", "UN", 468), ("Notebook 14\" Core i5 16GB SSD 512GB", "84713012", "UN", 4290),
                    ("Monitor LED 24\" Full HD IPS", "85285200", "UN", 899), ("Mouse óptico USB", "84716053", "UN", 29.9),
                    ("Teclado ABNT2 USB", "84716052", "UN", 54.9), ("SSD 480GB SATA III", "84717012", "UN", 239),
                    ("Memória DDR4 8GB 3200MHz", "84733042", "UN", 189), ("Nobreak 1200VA bivolt", "85044040", "UN", 749),
                    ("Patch cord CAT6 1,5m", "85444200", "UN", 12.5), ("Access point Wi-Fi 6", "85176241", "UN", 690),
                    ("Webcam Full HD 1080p", "85258929", "UN", 219), ("Headset USB com microfone", "85183000", "UN", 149)],
    "limpeza": [("Detergente neutro 5L", "34022000", "GL", 28.9), ("Papel toalha interfolha (cx c/ 2400 fls)", "48182000", "CX", 64),
                ("Saco de lixo 100L (pct c/ 100)", "39232190", "PCT", 41.5), ("Desinfetante lavanda 5L", "38089419", "GL", 22.4),
                ("Álcool 70% 5L", "22071090", "GL", 39.9), ("Papel higiênico rolão 300m (fd c/ 8)", "48181000", "FD", 72),
                ("Sabonete líquido 5L", "34013000", "GL", 34.5), ("Pano de chão alvejado", "63079010", "UN", 6.9),
                ("Luva de látex multiuso (par)", "40151900", "PAR", 5.8), ("Água sanitária 5L", "28289011", "GL", 16.9)],
    "eletrica": [("Cabo flexível 2,5mm² (rolo 100m)", "85444900", "RL", 219), ("Disjuntor DIN 32A monopolar", "85362000", "UN", 18.4),
                 ("Tomada 2P+T 10A com placa", "85366910", "UN", 9.8), ("Lâmpada LED tubular 18W", "85395000", "UN", 14.9),
                 ("Luminária LED de embutir 40W", "94051093", "UN", 129), ("Quadro de distribuição 12 disjuntores", "85371090", "UN", 98),
                 ("Eletroduto corrugado 25mm (rolo 50m)", "39173900", "RL", 79), ("Fita isolante 20m", "39191010", "UN", 7.5),
                 ("Interruptor simples 10A", "85365090", "UN", 8.2), ("Refletor LED 100W IP66", "94054090", "UN", 159)],
    "escritorio": [("Papel sulfite A4 75g (cx c/ 10 resmas)", "48025610", "CX", 259), ("Caneta esferográfica azul (cx c/ 50)", "96081000", "CX", 39.9),
                   ("Grampeador de mesa 26/6", "84729010", "UN", 34.9), ("Pasta suspensa kraft (cx c/ 50)", "48203000", "CX", 89),
                   ("Toner compatível HP 85A", "84439933", "UN", 79.9), ("Bloco autoadesivo 76x76 (pct c/ 4)", "48201000", "PCT", 18.5),
                   ("Envelope saco kraft 240x340 (cx c/ 250)", "48171000", "CX", 115), ("Clips galvanizado 2/0 (cx c/ 500g)", "73191000", "CX", 15.9)],
    "epi": [("Luva nitrílica descartável (cx c/ 100)", "40151900", "CX", 32.5), ("Óculos de proteção incolor", "90049010", "UN", 14.9),
            ("Protetor auricular plug (par)", "39269090", "PAR", 2.35), ("Capacete de segurança aba frontal", "65061000", "UN", 27.9),
            ("Botina de segurança bico PVC", "64029990", "PAR", 89), ("Máscara PFF2 (cx c/ 20)", "63079010", "CX", 59),
            ("Colete refletivo", "62114300", "UN", 19.9), ("Cinto de segurança paraquedista", "63079090", "UN", 189)],
    "alimentos": [("Café torrado e moído 500g", "09012100", "PCT", 18.9), ("Açúcar refinado 1kg", "17019900", "PCT", 4.89),
                  ("Água mineral 20L", "22011000", "GL", 12), ("Biscoito cream cracker 400g", "19053100", "PCT", 5.9),
                  ("Copo descartável 180ml (cx c/ 2500)", "39241000", "CX", 98), ("Leite UHT integral 1L (cx c/ 12)", "04012010", "CX", 59.9),
                  ("Chá mate 250g", "09030090", "PCT", 9.5), ("Adoçante líquido 100ml", "21069029", "UN", 6.9)],
    "ferragens": [("Furadeira de impacto 650W", "84672100", "UN", 289), ("Jogo de chaves combinadas 12 pç", "82041100", "JG", 159.9),
                  ("Parafuso sextavado 3/8\" (cx c/ 100)", "73181500", "CX", 48), ("Trena 5m emborrachada", "90173010", "UN", 24.9),
                  ("Cimento CP II 50kg", "25232910", "SC", 38.5), ("Disco de corte 7\"", "68042211", "UN", 9.9),
                  ("Escada alumínio 7 degraus", "76169900", "UN", 279), ("Alicate universal 8\"", "82032090", "UN", 39.9)],
    "moveis": [("Cadeira giratória ergonômica", "94013090", "UN", 689), ("Mesa de escritório 1,20m", "94033000", "UN", 549),
               ("Armário de aço 2 portas", "94031000", "UN", 1190), ("Gaveteiro volante 3 gavetas", "94033000", "UN", 429),
               ("Estação de trabalho em L", "94033000", "UN", 1390)],
}
DESTINATARIOS_NOMES = ["Comercial Serra Azul Ltda", "Atlântica Facilities S.A.", "Hospital São Lucas Ltda", "Colégio Nova Geração Ltda",
                       "Construtora Pedra Forte Ltda", "Supermercado Bom Preço do Sertão Ltda", "Clínica Vida Plena Ltda",
                       "Hotel Mar e Sol Ltda", "Indústria Têxtil Cariri S.A.", "Transportadora Rota Norte Ltda",
                       "Faculdade Integrada do Nordeste Ltda", "Condomínio Empresarial Torre Sul", "Laboratório Diagnose Ltda",
                       "Rede Farmácia Popular do Vale Ltda", "Agropecuária Boa Safra Ltda", "Call Center Conecta Ltda",
                       "Restaurante Sabor da Terra Ltda", "Escritório Contábil Exato Ltda", "Shopping Center Avenida Ltda",
                       "Metalúrgica União Ltda"]
TRANSPORTADORAS = ["Translog Transporte e Logística Ltda", "Rodoviário Nordeste Cargas Ltda", "Expresso Sertanejo Ltda",
                   "Rápido Litoral Transportes Ltda", "Expresso Carnaúba Cargas Ltda", "Via Norte Logística Ltda"]

DIVERGENCIAS = [
    ("total_nota", "valor total da nota difere da soma dos itens"),
    ("item_errado", "preço total de um item não bate com qtde x preço unitário"),
    ("faturas", "soma das parcelas (faturas) diferente do total da nota"),
    ("cnpj", "CNPJ do emitente com dígito verificador inválido"),
    ("datas", "data de saída anterior à data de emissão"),
    ("icms", "valor do ICMS não corresponde à base x alíquota"),
    ("chave", "chave de acesso com dígito verificador inválido"),
]


def endereco(uf=None):
    uf = uf or rng.choice(list(CIDADES))
    cid, cep2, ddd = rng.choice(CIDADES[uf])
    rua = rng.choice(RUAS)
    num = rng.randint(10, 4800)
    log = f"{rua} {num}" if rua.endswith("Km") else f"{rua}, {num}"
    cep = f"{cep2}.{rng.randint(0, 999):03d}-{rng.choice(['000', '010', '100', '250', '480', '900'])}"
    fone = f"({ddd}) {rng.choice('3234')}{rng.randint(100, 999)}-{rng.randint(1000, 9999)}"
    return dict(uf=uf, cid=cid, log=log, bairro=rng.choice(BAIRROS), cep=cep, fone=fone)


def ie():
    return f"{rng.randint(10, 99)}.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}"


def criar_emitentes(n=45):
    out, usados = [], set()
    while len(out) < n:
        seg = rng.choice(list(TIPOS_EMIT))
        pref = rng.choice(PREFIXOS)
        nome = f"{pref} {rng.choice(TIPOS_EMIT[seg])} {rng.choice(SUFIXOS)}"
        if nome in usados:
            continue
        usados.add(nome)
        e = endereco()
        dominio = so_ascii(pref).lower().replace(" ", "") + so_ascii(seg)[:4]
        out.append(dict(nome=nome, seg=seg, cnpj=novo_cnpj(), ie=ie(), site=f"www.{dominio}.com.br",
                        sigla=pref.split()[0], cor=rng.choice([(0.1, 0.1, 0.1), (0.05, 0.25, 0.55), (0.6, 0.1, 0.1),
                                                               (0.0, 0.4, 0.25), (0.35, 0.2, 0.5), (0.8, 0.4, 0.0)]), **e))
    return out


def so_ascii(s):
    tr = str.maketrans("áàâãéêíóôõúçÁÂÃÉÍÓÚÇ", "aaaaeeiooouc" + "AAAEIOUC")
    return s.translate(tr)


def criar_destinatarios():
    out = []
    for nome in DESTINATARIOS_NOMES:
        out.append(dict(nome=nome, cnpj=novo_cnpj(), ie=ie(), **endereco()))
    return out


# ---------------------------------------------------------------- montagem da nota
def montar_nota(i, emit, dest, transp, divergencia):
    num = 1000 + i * rng.randint(1, 3) + rng.randint(0, 50)
    serie = rng.choice([1, 1, 1, 2, 3])
    emissao = date(2026, 1, 2) + timedelta(days=rng.randint(0, 315))
    saida = emissao + timedelta(days=rng.choice([0, 0, 0, 1, 2]))
    if divergencia == "datas":
        saida = emissao - timedelta(days=rng.randint(2, 6))
    hora = f"{rng.randint(7, 18):02d}:{rng.randint(0, 59):02d}"
    interna = emit["uf"] == dest["uf"]
    cfop = "5.102" if interna else "6.102"
    internas = {"CE": 20.0, "PE": 20.5, "BA": 20.5, "PB": 20.0, "RN": 18.0, "AL": 19.0, "SE": 19.0, "PI": 21.0,
                "MA": 22.0, "SP": 18.0, "MG": 18.0, "GO": 19.0, "PR": 19.5}
    sul_sudeste = {"SP", "MG", "PR"}
    if interna:
        aliq = internas[emit["uf"]]
    elif emit["uf"] in sul_sudeste and dest["uf"] not in sul_sudeste:
        aliq = 7.0
    else:
        aliq = 12.0

    cat = CATALOGO[emit["seg"]]
    escolhidos = rng.sample(cat, k=min(len(cat), rng.choice([1, 2, 2, 3, 3, 3, 4, 4, 5, 6, 7])))
    pref_cod = emit["sigla"][0].upper()
    itens = []
    for k, (desc, ncm, un, preco) in enumerate(escolhidos):
        p = round(preco * rng.uniform(0.9, 1.15), 2)
        q = rng.choice([1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 24, 30, 40, 50]) if p < 300 else rng.choice([1, 1, 2, 2, 3, 4, 5, 6])
        tot = round(q * p, 2)
        ipi_aliq = rng.choice([0, 0, 0, 5, 10]) if emit["seg"] in ("informatica", "eletrica", "ferragens", "moveis") else 0
        itens.append(dict(cod=f"{pref_cod}{rng.randint(1, 9)}{k + 1:03d}", desc=desc, ncm=ncm, cst="000", cfop=cfop, un=un,
                          q=q, p=p, tot=tot, bc=tot, icms=round(tot * aliq / 100, 2), ipi=round(tot * ipi_aliq / 100, 2),
                          aliq=aliq, aliq_ipi=ipi_aliq))
    prod = round(sum(it["tot"] for it in itens), 2)
    if divergencia == "item_errado":
        it = rng.choice(itens)
        it["tot"] = round(it["tot"] + rng.choice([100, 150, 200, 300, 500, 1000]), 2)  # só o item mostra o valor errado
    icms = round(sum(it["icms"] for it in itens), 2)
    if divergencia == "icms":
        icms = round(icms * rng.choice([1.1, 0.85, 1.25]), 2)
    ipi = round(sum(it["ipi"] for it in itens), 2)
    frete = 0.0 if rng.random() < 0.6 else round(rng.uniform(35, 480), 2)
    seguro = 0.0 if rng.random() < 0.85 else round(prod * 0.003, 2)
    desconto = 0.0 if rng.random() < 0.75 else round(prod * rng.choice([0.02, 0.03, 0.05]), 2)
    outras = 0.0
    total = round(prod + frete + seguro + ipi + outras - desconto, 2)
    total_impresso = total
    if divergencia == "total_nota":
        total_impresso = round(total + rng.choice([900, 450, 1200, 75.5, 300, 2000]), 2)

    n_parc = rng.choice([1, 1, 2, 3, 3, 4, 6]) if total > 500 else 1
    base = round(total / n_parc, 2)
    parcelas = [base] * (n_parc - 1) + [round(total - base * (n_parc - 1), 2)]
    if divergencia == "faturas":
        if n_parc == 1:
            n_parc = 2
            parcelas = [round(total / 2, 2), round(total / 2, 2)]
        parcelas[-1] = round(parcelas[-1] - rng.choice([250, 100, 380, 50]), 2)
    prazo = rng.choice([28, 30, 30])
    vencs = [emissao + timedelta(days=prazo * (k + 1)) for k in range(n_parc)]

    cnpj_emit = emit["cnpj"]
    if divergencia == "cnpj":
        dig = so_dig(cnpj_emit)
        dig = dig[:12] + str((int(dig[12]) + rng.randint(1, 8)) % 10) + dig[13]
        cnpj_emit = f"{dig[:2]}.{dig[2:5]}.{dig[5:8]}/{dig[8:12]}-{dig[12:]}"

    cnf = f"{rng.randint(10000000, 99999999)}"
    c43 = (UF_COD[emit["uf"]] + emissao.strftime("%y%m") + so_dig(emit["cnpj"]) + "55" + f"{serie:03d}" +
           f"{num:09d}" + "1" + cnf)
    dvc = dv_chave(c43)
    if divergencia == "chave":
        dvc = str((int(dvc) + rng.randint(1, 8)) % 10)
    chave = c43 + dvc

    peso_liq = round(sum(it["q"] for it in itens) * rng.uniform(0.3, 6), 2)
    volumes = max(1, int(sum(it["q"] for it in itens) / rng.choice([4, 6, 10])))
    protocolo = f"{UF_COD[emit['uf']]}{emissao.strftime('%y')}{rng.randint(10 ** 10, 10 ** 11 - 1)}"
    return dict(
        ordem=i, num=f"{num:09d}", num_curto=f"{num:06d}", serie=serie, emit=emit, cnpj_emit=cnpj_emit, dest=dest,
        transp=transp, emissao=emissao, saida=saida, hora=hora, itens=itens, prod=prod, icms=icms, ipi=ipi, frete=frete,
        seguro=seguro, desconto=desconto, outras=outras, total=total_impresso, total_correto=total, parcelas=parcelas,
        vencs=vencs, chave=chave, divergencia=divergencia, peso_liq=peso_liq, peso_bruto=round(peso_liq * 1.06, 2),
        volumes=volumes, protocolo=protocolo, frete_conta=rng.choice(["0-Emitente", "1-Destinatário", "0-Emitente"]),
        placa=f"{''.join(rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(3))}-{rng.randint(1, 9)}{rng.choice('ABCDEFGHIJ')}{rng.randint(10, 99)}",
        pedido=f"PV-{rng.randint(10000, 99999)}/{emissao.strftime('%y')}", im=f"{rng.randint(100000, 999999)}-{rng.randint(0, 9)}",
    )


# ---------------------------------------------------------------- desenho
def caixa(c, x, y, w, h, rotulo, valor="", tam=8.5, negrito=False, direita=False, cor=None):
    c.rect(x, y, w, h)
    c.setFont("Helvetica", 5.5)
    c.drawString(x + 2, y + h - 6.5, rotulo)
    if valor:
        if cor:
            c.setFillColorRGB(*cor)
        c.setFont("Helvetica-Bold" if negrito else "Helvetica", tam)
        if direita:
            c.drawRightString(x + w - 3, y + 3, valor)
        else:
            c.drawString(x + 3, y + 3, valor)
        c.setFillColorRGB(0, 0, 0)


def codigo_barras(c, x, y, w, h, semente):
    r = random.Random(semente)
    fim = x + w
    c.rect(x, y, 1.2, h, fill=1, stroke=0)
    x += 2.4
    while x < fim - 3:
        bw = r.choice([0.6, 0.6, 1.2, 1.8])
        c.rect(x, y, bw, h, fill=1, stroke=0)
        x += bw + r.choice([0.6, 1.2, 1.8])
    c.rect(fim - 1.2, y, 1.2, h, fill=1, stroke=0)


def logo(c, x, y, e):
    c.setFillColorRGB(*e["cor"])
    p = c.beginPath()
    p.moveTo(x, y)
    p.lineTo(x + 14, y + 34)
    p.lineTo(x + 22, y + 34)
    p.lineTo(x + 36, y)
    p.lineTo(x + 28, y)
    p.lineTo(x + 18, y + 25)
    p.lineTo(x + 8, y)
    p.close()
    c.drawPath(p, fill=1, stroke=0)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(x + 38, y + 10, e["sigla"][:9])
    c.setFont("Helvetica", 8)
    rot = {"informatica": "Informática", "limpeza": "Limpeza", "eletrica": "Elétrica", "escritorio": "Escritório",
           "epi": "Segurança", "alimentos": "Alimentos", "ferragens": "Ferragens", "moveis": "Móveis"}
    c.drawString(x + 8, y - 10, rot[e["seg"]])
    c.setFillColorRGB(0, 0, 0)


def quebrar(txt, n):
    linhas, atual = [], ""
    for p in txt.split():
        if len(atual) + len(p) + 1 > n:
            linhas.append(atual)
            atual = p
        else:
            atual = f"{atual} {p}".strip()
    return linhas + ([atual] if atual else [])


def desenhar(n) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"DANFE {n['num_curto']} - {n['emit']['nome']}")
    W, H = A4
    m = 20
    lw = W - 2 * m
    y = H - m
    c.setLineWidth(0.5)
    e, dst, t = n["emit"], n["dest"], n["transp"]

    # canhoto
    c.rect(m, y - 32, lw - 92, 32)
    c.setFont("Helvetica", 6)
    c.drawString(m + 3, y - 8, f"RECEBEMOS DE {e['nome'].upper()} OS PRODUTOS/SERVIÇOS CONSTANTES DA NOTA FISCAL INDICADA AO LADO")
    c.line(m, y - 14, m + lw - 92, y - 14)
    c.line(m + 110, y - 32, m + 110, y - 14)
    c.drawString(m + 3, y - 20, "DATA DE RECEBIMENTO")
    c.drawString(m + 113, y - 20, "IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR")
    c.rect(W - m - 92, y - 32, 92, 32)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(W - m - 46, y - 11, "NF-e")
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(W - m - 46, y - 21, f"Nº {n['num_curto']}")
    c.setFont("Helvetica", 7)
    c.drawCentredString(W - m - 46, y - 29, f"SÉRIE {n['serie']}")
    y -= 38
    c.setDash(2, 2)
    c.line(m, y, W - m, y)
    c.setDash()
    y -= 6

    # cabeçalho
    hh = 96
    c.rect(m, y - hh, 238, hh)
    logo(c, m + 8, y - 46, e)
    c.setFont("Helvetica-Bold", 9)
    linhas_nome = quebrar(e["nome"], 26)[:2]
    for k, ln in enumerate(linhas_nome):
        c.drawString(m + 100, y - 14 - k * 10, ln)
    yy = y - 18 - len(linhas_nome) * 10
    c.setFont("Helvetica", 6.5)
    for ln in [e["log"], f"{e['bairro']}", f"{e['cid']} - {e['uf']} - CEP {e['cep']}", f"Fone: {e['fone']}", e["site"]]:
        c.drawString(m + 100, yy, ln)
        yy -= 8.5
    c.rect(m + 238, y - hh, 102, hh)
    c.setFont("Helvetica-Bold", 14)
    c.drawCentredString(m + 289, y - 15, "DANFE")
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(m + 289, y - 25, "Documento Auxiliar da")
    c.drawCentredString(m + 289, y - 33, "Nota Fiscal Eletrônica")
    c.drawString(m + 244, y - 45, "0 - ENTRADA")
    c.drawString(m + 244, y - 53, "1 - SAÍDA")
    c.rect(m + 312, y - 56, 16, 14)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(m + 320, y - 52, "1")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(m + 244, y - 69, f"Nº {n['num'][:3]}.{n['num'][3:6]}.{n['num'][6:]}")
    c.setFont("Helvetica", 7)
    c.drawString(m + 244, y - 80, f"SÉRIE: {n['serie']:03d}")
    c.drawString(m + 244, y - 89, "Página 1 de 1")
    c.rect(m + 340, y - hh, lw - 340, hh)
    codigo_barras(c, m + 348, y - 42, lw - 356, 34, n["chave"])
    c.line(m + 340, y - 48, W - m, y - 48)
    c.setFont("Helvetica", 5.5)
    c.drawString(m + 342, y - 54, "CHAVE DE ACESSO")
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(m + 344, y - 64, " ".join(n["chave"][i:i + 4] for i in range(0, 44, 4)))
    c.line(m + 340, y - 70, W - m, y - 70)
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(m + 340 + (lw - 340) / 2, y - 79, "Consulta de autenticidade no portal nacional da NF-e")
    c.drawCentredString(m + 340 + (lw - 340) / 2, y - 88, "www.nfe.fazenda.gov.br/portal ou no site da Sefaz Autorizadora")
    y -= hh

    caixa(c, m, y - 20, 340, 20, "NATUREZA DA OPERAÇÃO", "VENDA DE MERCADORIA ADQUIRIDA DE TERCEIROS" if rng.random() < 0.5 else "VENDA DE MERCADORIAS")
    caixa(c, m + 340, y - 20, lw - 340, 20, "PROTOCOLO DE AUTORIZAÇÃO DE USO", "DOCUMENTO SEM VALOR FISCAL",
          negrito=True, cor=(0.8, 0, 0))
    y -= 20
    caixa(c, m, y - 20, 160, 20, "INSCRIÇÃO ESTADUAL", e["ie"])
    caixa(c, m + 160, y - 20, 180, 20, "INSCRIÇÃO ESTADUAL DO SUBST. TRIBUT.", "")
    caixa(c, m + 340, y - 20, lw - 340, 20, "CNPJ", n["cnpj_emit"])
    y -= 24

    def titulo(txt):
        nonlocal y
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(m, y - 8, txt)
        y -= 10

    titulo("DESTINATÁRIO / REMETENTE")
    caixa(c, m, y - 20, 330, 20, "NOME / RAZÃO SOCIAL", dst["nome"])
    caixa(c, m + 330, y - 20, 130, 20, "CNPJ / CPF", dst["cnpj"])
    caixa(c, m + 460, y - 20, lw - 460, 20, "DATA DA EMISSÃO", d(n["emissao"]))
    y -= 20
    caixa(c, m, y - 20, 260, 20, "ENDEREÇO", dst["log"])
    caixa(c, m + 260, y - 20, 130, 20, "BAIRRO / DISTRITO", dst["bairro"])
    caixa(c, m + 390, y - 20, 70, 20, "CEP", dst["cep"])
    caixa(c, m + 460, y - 20, lw - 460, 20, "DATA DA SAÍDA/ENTRADA", d(n["saida"]))
    y -= 20
    caixa(c, m, y - 20, 220, 20, "MUNICÍPIO", dst["cid"])
    caixa(c, m + 220, y - 20, 110, 20, "FONE / FAX", dst["fone"])
    caixa(c, m + 330, y - 20, 30, 20, "UF", dst["uf"])
    caixa(c, m + 360, y - 20, 100, 20, "INSCRIÇÃO ESTADUAL", dst["ie"])
    caixa(c, m + 460, y - 20, lw - 460, 20, "HORA DA SAÍDA", n["hora"])
    y -= 24

    titulo("FATURA / DUPLICATAS")
    np_ = len(n["parcelas"])
    por_linha = 4
    cw = lw / por_linha
    linhas = (np_ + por_linha - 1) // por_linha
    for k in range(linhas * por_linha):
        lx = m + (k % por_linha) * cw
        ly = y - 22 - (k // por_linha) * 22
        c.rect(lx, ly, cw, 22)
        if k < np_:
            c.setFont("Helvetica", 5.5)
            c.drawString(lx + 2, ly + 15, "Número")
            c.drawString(lx + 2, ly + 8.5, "Vencimento")
            c.drawString(lx + 2, ly + 2, "Valor")
            c.setFont("Helvetica", 6.5)
            c.drawRightString(lx + cw - 3, ly + 15, f"{n['num_curto']}/{k + 1:03d}")
            c.drawRightString(lx + cw - 3, ly + 8.5, d(n["vencs"][k]))
            c.drawRightString(lx + cw - 3, ly + 2, f"R$ {brl(n['parcelas'][k])}")
    y -= 22 * linhas + 4

    titulo("CÁLCULO DO IMPOSTO")
    q = lw / 5
    vals1 = [("BASE DE CÁLC. DO ICMS", brl(n["prod"])), ("VALOR DO ICMS", brl(n["icms"])),
             ("BASE DE CÁLC. ICMS S.T.", "0,00"), ("VALOR DO ICMS SUBST.", "0,00"),
             ("V. TOTAL PRODUTOS", brl(n["prod"]))]
    vals2 = [("VALOR DO FRETE", brl(n["frete"])), ("VALOR DO SEGURO", brl(n["seguro"])), ("DESCONTO", brl(n["desconto"])),
             ("OUTRAS DESPESAS / V. IPI", f"{brl(n['outras'])} / {brl(n['ipi'])}"), ("V. TOTAL DA NOTA", brl(n["total"]))]
    for k, (r, v) in enumerate(vals1):
        caixa(c, m + k * q, y - 20, q, 20, r, v, direita=True)
    y -= 20
    for k, (r, v) in enumerate(vals2):
        caixa(c, m + k * q, y - 20, q, 20, r, v, direita=True, negrito=(k == 4), tam=9 if k == 4 else 8.5)
    y -= 24

    titulo("TRANSPORTADOR / VOLUMES TRANSPORTADOS")
    caixa(c, m, y - 20, 200, 20, "NOME / RAZÃO SOCIAL", t["nome"], tam=7.5)
    caixa(c, m + 200, y - 20, 85, 20, "FRETE POR CONTA", n["frete_conta"], tam=7.5)
    caixa(c, m + 285, y - 20, 65, 20, "CÓDIGO ANTT", t["antt"], tam=7.5)
    caixa(c, m + 350, y - 20, 60, 20, "PLACA DO VEÍCULO", n["placa"], tam=7.5)
    caixa(c, m + 410, y - 20, 22, 20, "UF", t["uf"], tam=7.5)
    caixa(c, m + 432, y - 20, lw - 432, 20, "CNPJ / CPF", t["cnpj"], tam=7.5)
    y -= 20
    caixa(c, m, y - 20, 250, 20, "ENDEREÇO", t["log"], tam=7.5)
    caixa(c, m + 250, y - 20, 160, 20, "MUNICÍPIO", t["cid"], tam=7.5)
    caixa(c, m + 410, y - 20, 22, 20, "UF", t["uf"], tam=7.5)
    caixa(c, m + 432, y - 20, lw - 432, 20, "INSCRIÇÃO ESTADUAL", t["ie"], tam=7.5)
    y -= 20
    sx = lw / 6
    for k, (r, v) in enumerate([("QUANTIDADE", str(n["volumes"])), ("ESPÉCIE", "VOLUMES"), ("MARCA", ""),
                                ("NUMERAÇÃO", ""), ("PESO BRUTO", brl(n["peso_bruto"])), ("PESO LÍQUIDO", brl(n["peso_liq"]))]):
        caixa(c, m + k * sx, y - 20, sx, 20, r, v, tam=7.5, direita=k >= 4)
    y -= 24

    titulo("DADOS DOS PRODUTOS / SERVIÇOS")
    cols = [("CÓDIGO", 36), ("DESCRIÇÃO DO PRODUTO / SERVIÇO", 134), ("NCM/SH", 38), ("CST", 20), ("CFOP", 24),
            ("UN", 20), ("QUANT.", 30), ("V. UNIT.", 40), ("V. TOTAL", 44), ("BC ICMS", 44), ("V. ICMS", 36),
            ("V. IPI", 30), ("ALÍQ. ICMS", 31), ("ALÍQ. IPI", 0)]
    cols[-1] = ("ALÍQ. IPI", lw - sum(w for _, w in cols[:-1]))
    x = m
    for nome, w in cols:
        c.rect(x, y - 12, w, 12)
        c.setFont("Helvetica-Bold", 4.8)
        c.drawCentredString(x + w / 2, y - 8.5, nome)
        x += w
    y -= 12
    num_dir = {"QUANT.", "V. UNIT.", "V. TOTAL", "BC ICMS", "V. ICMS", "V. IPI", "ALÍQ. ICMS", "ALÍQ. IPI"}
    for it in n["itens"]:
        vals = [it["cod"], it["desc"], it["ncm"], it["cst"], it["cfop"], it["un"], qtd(it["q"]), brl(it["p"]),
                brl(it["tot"]), brl(it["bc"]), brl(it["icms"]), brl(it["ipi"]), brl(it["aliq"]), brl(it["aliq_ipi"])]
        x = m
        for (nome, w), v in zip(cols, vals):
            c.setFont("Helvetica", 6)
            if nome in num_dir:
                c.drawRightString(x + w - 2, y - 9, v)
            elif nome.startswith("DESCRI"):
                c.drawString(x + 2, y - 9, v[:38])
            else:
                c.drawCentredString(x + w / 2, y - 9, v)
            x += w
        y -= 12
    altura_min = max(0, 7 - len(n["itens"])) * 12
    y_ini = y + 12 * len(n["itens"])
    y -= altura_min
    x = m
    for _, w in cols:
        c.rect(x, y, w, y_ini - y)
        x += w
    y -= 4

    titulo("CÁLCULO DO ISSQN")
    qi = lw / 4
    for k, (r, v) in enumerate([("INSCRIÇÃO MUNICIPAL", e.get("im", n["im"])), ("VALOR TOTAL DOS SERVIÇOS", "0,00"),
                                ("BASE DE CÁLCULO DO ISSQN", "0,00"), ("VALOR DO ISSQN", "0,00")]):
        caixa(c, m + k * qi, y - 20, qi, 20, r, v, direita=k > 0)
    y -= 24

    titulo("DADOS ADICIONAIS")
    hda = max(60, y - m - 26)
    c.rect(m, y - hda, lw * 0.62, hda)
    c.rect(m + lw * 0.62, y - hda, lw * 0.38, hda)
    c.setFont("Helvetica", 5.5)
    c.drawString(m + 2, y - 6.5, "INFORMAÇÕES COMPLEMENTARES")
    c.drawString(m + lw * 0.62 + 2, y - 6.5, "RESERVADO AO FISCO")
    obs = [f"Pedido de venda: {n['pedido']}.",
           f"Condição de pagamento: {len(n['parcelas'])} parcela(s)." if len(n["parcelas"]) > 1 else "Condição de pagamento: à vista.",
           f"Entrega: até {rng.choice([3, 5, 7, 10])} dias úteis.",
           "NF-e emitida em ambiente de homologação - sem valor fiscal."]
    if n["emit"]["uf"] != n["dest"]["uf"]:
        obs.insert(2, "ICMS interestadual conforme Resolução do Senado 22/89.")
    c.setFont("Helvetica", 7)
    for k, ln in enumerate(obs):
        c.drawString(m + 4, y - 17 - k * 9, ln)

    c.setFont("Helvetica", 5.5)
    c.drawString(m, m - 8, f"Impresso em {d(n['emissao'])} {n['hora']}")
    c.setFillColorRGB(0.8, 0, 0)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(W / 2, m - 8, "AMBIENTE DE HOMOLOGAÇÃO — DOCUMENTO DEMONSTRATIVO SEM VALOR FISCAL")
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 5.5)
    c.drawRightString(W - m, m - 8, f"Teste Concilia AI · {n['ordem']}/{TOTAL}")

    # marca d'água leve
    c.saveState()
    c.setFillColorRGB(0.85, 0.85, 0.85)
    c.setFillAlpha(0.35)
    c.setFont("Helvetica-Bold", 46)
    c.translate(W / 2, H / 2)
    c.rotate(35)
    c.drawCentredString(0, 0, "SEM VALOR FISCAL")
    c.restoreState()

    c.showPage()
    c.save()
    return buf.getvalue()


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    emitentes = criar_emitentes()
    for e in emitentes:
        e["im"] = f"{rng.randint(100000, 999999)}-{rng.randint(0, 9)}"
    destinatarios = criar_destinatarios()
    transportadoras = []
    for nome in TRANSPORTADORAS:
        en = endereco()
        transportadoras.append(dict(nome=nome, cnpj=novo_cnpj(), ie=ie(), antt=f"{rng.randint(10 ** 7, 10 ** 8 - 1)}",
                                    log=en["log"], cid=en["cid"], uf=en["uf"]))

    # 75% limpas, 25% com divergência
    plano = [None] * TOTAL
    idx = rng.sample(range(TOTAL), k=TOTAL // 4)
    for k, j in enumerate(idx):
        plano[j] = DIVERGENCIAS[k % len(DIVERGENCIAS)][0]

    notas, usados = [], set()
    for i in range(1, TOTAL + 1):
        emit = rng.choice(emitentes)
        # destinatário quase sempre da região do emitente
        dest = rng.choice(destinatarios)
        n = montar_nota(i, emit, dest, rng.choice(transportadoras), plano[i - 1])
        while (emit["cnpj"], n["num"]) in usados:
            n["num"] = f"{int(n['num']) + 1:09d}"
            n["num_curto"] = n["num"][-6:]
        usados.add((emit["cnpj"], n["num"]))
        notas.append(n)

    juntas = fitz.open()
    desc = dict(DIVERGENCIAS)
    with open(SAIDA / "gabarito.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["ordem", "arquivo", "numero", "serie", "emitente", "cnpj_emitente", "destinatario", "emissao",
                    "valor_total_impresso", "valor_total_correto", "qtd_itens", "divergencia", "descricao"])
        for n in notas:
            b = desenhar(n)
            nome = f"DANFE_{n['num_curto']}_{n['ordem']:03d}.pdf"
            (SAIDA / nome).write_bytes(b)
            juntas.insert_pdf(fitz.open(stream=b, filetype="pdf"))
            w.writerow([n["ordem"], nome, n["num_curto"], n["serie"], n["emit"]["nome"], n["cnpj_emit"], n["dest"]["nome"],
                        d(n["emissao"]), brl(n["total"]), brl(n["total_correto"]), len(n["itens"]),
                        n["divergencia"] or "nenhuma", desc.get(n["divergencia"], "")])
    juntas.save(SAIDA / "ConciliaAI_300_DANFEs.pdf", deflate=True, garbage=3)
    pdfs = list(SAIDA.glob("DANFE_*.pdf"))
    print(len(pdfs), "PDFs individuais;", sum(p.stat().st_size for p in pdfs) // 1024, "KB no total")
    print("Arquivo único:", (SAIDA / "ConciliaAI_300_DANFEs.pdf").stat().st_size // 1024, "KB")
    print("Com divergência:", sum(1 for n in notas if n["divergencia"]))


if __name__ == "__main__":
    main()
