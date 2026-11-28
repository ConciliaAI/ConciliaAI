"""Gera casos-de-teste/divergencias/: contratos em PDF e NFS-e em XML em que TODA nota tem divergência.

Dados fictícios, mas com cara de documento real: razão social completa, objeto detalhado, valores quebrados,
retenções no valor líquido, descrição de serviço como o fornecedor escreve. Os CNPJs são do gerador sintético
(87.000.xxx), válidos no dígito verificador e sem relação com empresas reais.

Uso (Windows): .venv\\Scripts\\python.exe ferramentas\\gerar_casos_divergencia.py
Envie primeiro os contratos e o aditivo (01 a 07) e depois as notas (10 em diante).
"""
import shutil
import sys
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf as fitz  # noqa: E402

from app import avaliacao, fiscal  # noqa: E402
from app.config import BASE  # noqa: E402

SAIDA = BASE / "casos-de-teste" / "divergencias"
NS = "{http://www.sped.fazenda.gov.br/nfse}"
TOMADOR = "Atlântica Facilities S.A."


def cnpj(i: int) -> str:
    return fiscal.fmt_cnpj(avaliacao._gerador().synthetic_cnpj(i))


CNPJ_ATLANTICA = cnpj(990)          # matriz (contratante em todos os contratos)
CNPJ_ATLANTICA_FILIAL = cnpj(991)   # outra empresa do grupo


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ------------------------------------------------------------------ fornecedores e contratos
F = {
    "limpeza": dict(i=611, nome="Limpar Bem Serviços de Conservação Ltda", contrato="CT-2026/014",
                    objeto="Prestação de serviços contínuos de limpeza, asseio e conservação predial da sede administrativa, "
                           "com fornecimento de mão de obra, materiais e equipamentos",
                    mensal=48750.00, ini="01/03/2026", fim="28/02/2027", ctrib="071001",
                    xtrib="Limpeza, manutenção e conservação de vias e logradouros públicos, imóveis, chaminés, piscinas, parques, jardins e congêneres"),
    "vigilancia": dict(i=612, nome="Guardião Segurança Patrimonial Ltda", contrato="CT-2025/031",
                       objeto="Prestação de serviços de vigilância patrimonial armada, 24 horas, com 6 postos de vigilância",
                       mensal=92400.00, ini="01/10/2025", fim="30/09/2026", ctrib="110201",
                       xtrib="Vigilância, segurança ou monitoramento de bens, pessoas e semoventes"),
    "clima": dict(i=613, nome="Climatiza Engenharia Térmica Ltda", contrato="CT-2026/022",
                  objeto="Manutenção preventiva e corretiva do sistema de climatização central, conforme PMOC",
                  mensal=18600.00, ini="01/05/2026", fim="30/04/2027", ctrib="140101",
                  xtrib="Lubrificação, limpeza, lustração, revisão, carga e recarga, conserto, restauração, blindagem, manutenção e conservação de máquinas"),
    "jardim": dict(i=614, nome="Verde Vivo Paisagismo e Jardinagem Ltda", contrato="CT-2026/009",
                   objeto="Serviços de jardinagem, paisagismo, poda e manutenção das áreas verdes",
                   mensal=12380.00, ini="01/02/2026", fim="31/01/2027", ctrib="071101",
                   xtrib="Decoração e jardinagem, inclusive corte e poda de árvores"),
    "refeicao": dict(i=615, nome="Sabor & Cia Alimentação Corporativa Ltda", contrato="CT-2026/017",
                     objeto="Fornecimento de refeições coletivas (almoço e lanche) no refeitório da sede, até 650 refeições por mês",
                     mensal=31200.00, ini="01/04/2026", fim="31/03/2027", ctrib="171101",
                     xtrib="Organização de festas e recepções; bufê"),
    "portaria": dict(i=616, nome="Facilitá Portaria e Recepção Ltda", contrato="CT-2026/005",
                     objeto="Serviços de portaria, recepção e controle de acesso, com 4 postos de 12x36",
                     mensal=36000.00, ini="02/01/2026", fim="31/12/2026", ctrib="170201",
                     xtrib="Datilografia, digitação, estenografia, expediente, secretaria em geral, resposta audível, redação, edição, interpretação, revisão, tradução, apoio e infraestrutura administrativa e congêneres"),
}
SEM_CONTRATO = dict(i=617, nome="Reforma Já Manutenção Predial ME", ctrib="070201",
                    xtrib="Execução, por administração, empreitada ou subempreitada, de obras de construção civil")

CLAUSULAS = [
    ("CLÁUSULA PRIMEIRA - DO OBJETO", "O objeto deste contrato será executado conforme o Termo de Referência (Anexo I), "
     "que integra o presente instrumento para todos os fins."),
    ("CLÁUSULA SEGUNDA - DO PREÇO E DO PAGAMENTO", "O pagamento será efetuado em até 30 (trinta) dias após o recebimento da nota "
     "fiscal de serviços, emitida em nome da CONTRATANTE, acompanhada das certidões de regularidade fiscal e trabalhista. "
     "Qualquer reajuste depende de termo aditivo assinado pelas partes."),
    ("CLÁUSULA TERCEIRA - DAS RETENÇÕES", "A CONTRATANTE reterá os tributos previstos na legislação (ISS, INSS, IRRF, PIS, COFINS e CSLL), "
     "quando aplicáveis, recolhendo-os em nome da CONTRATADA."),
    ("CLÁUSULA QUARTA - DAS OBRIGAÇÕES DA CONTRATADA", "Executar os serviços com pessoal qualificado e uniformizado; responder pelos "
     "encargos trabalhistas, previdenciários e fiscais; manter preposto para contato com a CONTRATANTE."),
    ("CLÁUSULA QUINTA - DA FISCALIZAÇÃO", "A execução será acompanhada por gestor designado pela CONTRATANTE, que atestará as notas "
     "fiscais antes do pagamento."),
    ("CLÁUSULA SEXTA - DA RESCISÃO", "O contrato poderá ser rescindido por qualquer das partes mediante aviso prévio de 30 (trinta) dias."),
    ("CLÁUSULA SÉTIMA - DO FORO", "Fica eleito o foro da Comarca de São Paulo/SP para dirimir questões oriundas deste contrato."),
]


def _pdf(destino: Path, paginas: list[list[str]]):
    doc = fitz.open()
    for linhas in paginas:
        pg = doc.new_page(width=595, height=842)
        y = 60
        for ln in linhas:
            negrito = ln.isupper() and len(ln) > 3
            for parte in _quebrar(ln, 92):
                pg.insert_text((56, y), parte, fontsize=10.5, fontname="hebo" if negrito else "helv")
                y += 15
            y += 4
    doc.save(destino, deflate=True)


def _quebrar(t: str, n: int) -> list[str]:
    out, atual = [], ""
    for w in t.split():
        if len(atual) + len(w) + 1 > n:
            out.append(atual)
            atual = w
        else:
            atual = f"{atual} {w}".strip()
    return out + [atual] if atual else out or [""]


def contrato_pdf(destino: Path, f: dict):
    meses = 12
    p1 = ["CONTRATO DE PRESTAÇÃO DE SERVIÇOS", "",
          f"Instrumento: {f['contrato']}",
          f"Contratante: {TOMADOR}",
          f"CNPJ contratante: {CNPJ_ATLANTICA}",
          f"Contratada: {f['nome']}",
          f"CNPJ contratada: {cnpj(f['i'])}",
          f"Objeto: {f['objeto']}",
          f"Valor mensal: {brl(f['mensal'])}",
          f"Valor global: {brl(f['mensal'] * meses)}",
          f"Vigência: {f['ini']} a {f['fim']}", "",
          "Pelo presente instrumento particular, as partes acima qualificadas têm entre si justo e contratado o que segue, "
          "mediante as cláusulas e condições abaixo."]
    p1 += [x for c in CLAUSULAS[:3] for x in (c[0], c[1])]
    p2 = [x for c in CLAUSULAS[3:] for x in (c[0], c[1])]
    p2 += ["", f"São Paulo, {f['ini']}.", "", "_______________________________", TOMADOR, "CONTRATANTE", "",
           "_______________________________", f["nome"], "CONTRATADA", "", "Testemunhas: ______________   ______________"]
    _pdf(destino, [p1, p2])


def aditivo_pdf(destino: Path, f: dict, numero: str, acrescimo: float, ini: str, fim: str, motivo: str):
    _pdf(destino, [["TERMO ADITIVO AO CONTRATO DE PRESTAÇÃO DE SERVIÇOS", "",
                    f"Número do aditivo: {numero}",
                    f"Contrato original: {f['contrato']}",
                    f"Contratada: {f['nome']}",
                    f"CNPJ contratada: {cnpj(f['i'])}",
                    f"Acréscimo mensal: {brl(acrescimo)}",
                    f"Vigência do aditivo: {ini} a {fim}", "",
                    "CLÁUSULA PRIMEIRA - DO OBJETO DO ADITIVO", motivo,
                    "CLÁUSULA SEGUNDA - DA RATIFICAÇÃO", "Ficam ratificadas as demais cláusulas do contrato original.",
                    "", f"São Paulo, {ini}.", "", "_______________________________", TOMADOR, "",
                    "_______________________________", f["nome"]]])


# ------------------------------------------------------------------ notas
def nota_xml(f: dict, numero: str, emissao: str, valor: float, descricao: str, tomador: str = CNPJ_ATLANTICA,
             retencao_inss: bool = True, seq: str = "01") -> bytes:
    inv = {"numero": numero, "data_emissao": emissao, "competencia": emissao[:7], "prestador_cnpj": cnpj(f["i"]),
           "tomador_cnpj": tomador, "descricao_servico": descricao, "valor_servico": f"{valor:.2f}",
           "invoice_id": f"NF-{f['i']}-{seq}"}  # seq muda a chave de acesso
    xml = fiscal.nfse_nacional_xml(inv, f["nome"], TOMADOR)
    # Só troca textos (a estrutura continua a do leiaute v1.01): São Paulo, endereço, código do serviço e líquido.
    ElementTree.register_namespace("", NS[1:-1])
    ElementTree.register_namespace("ds", "http://www.w3.org/2000/09/xmldsig#")
    raiz = ElementTree.fromstring(xml)
    troca = {"xLocEmi": "São Paulo", "xLocPrestacao": "São Paulo", "xTribNac": f["xtrib"], "cTribNac": f["ctrib"],
             "verAplic": "EmissorWeb_1.4.0", "xLgr": "Avenida Engenheiro Luís Carlos Berrini", "nro": str(1000 + f["i"]),
             "xBairro": "Cidade Monções", "UF": "SP", "CEP": "04571010", "opSimpNac": "1", "pTotTribSN": None,
             "ambGer": "1", "tpAmb": "1"}
    for el in raiz.iter():
        tag = el.tag.replace(NS, "")
        if tag in troca and troca[tag] is not None:
            el.text = troca[tag]
        if tag in ("cMun", "cLocEmi", "cLocPrestacao"):
            el.text = "3550308"
    # Valor líquido: ISS retido (5%) e, na cessão de mão de obra, INSS (11%) e federais (4,65% + IR 1%).
    liquido = valor * (1 - 0.05 - (0.11 if retencao_inss else 0) - 0.0465 - 0.01)
    for el in raiz.iter(f"{NS}vLiq"):
        el.text = f"{liquido:.2f}"
    out = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(raiz, encoding="utf-8")
    n = fiscal.ler_nfse_xml(out)  # garante que a Concilia lê o que foi gerado
    assert n["numero"] == str(int(numero)) and abs(n["valor"] - valor) < 0.01, n
    return out


def main():
    if SAIDA.exists():
        shutil.rmtree(SAIDA)
    SAIDA.mkdir(parents=True)

    for k, nome in (("limpeza", "01"), ("vigilancia", "02"), ("clima", "03"), ("jardim", "04"),
                    ("refeicao", "05"), ("portaria", "06")):
        contrato_pdf(SAIDA / f"{nome}-contrato-{F[k]['contrato'].replace('/', '-')}-{k}.pdf", F[k])
    aditivo_pdf(SAIDA / "07-aditivo-01-CT-2026-005-portaria.pdf", F["portaria"], "01", 4500.00, "01/04/2026", "30/09/2026",
                "Inclusão temporária de 1 (um) posto de recepção diurno durante a reforma do saguão, pelo período indicado.")

    notas = [
        ("10", "limpeza", "4187", "2026-11-05", 51090.00,
         "Prestação de serviços de limpeza, asseio e conservação predial - competência 10/2026. Contrato CT-2026/014. "
         "Valor com reajuste de 4,8% (IPCA) a partir de outubro/2026.",
         "Valor acima do contratado: reajuste de 4,8% sem aditivo (R$ 2.340,00 a mais)"),
        ("11", "vigilancia", "9921", "2026-11-03", 92400.00,
         "Serviços de vigilância patrimonial armada 24h - 6 postos - competência 10/2026. Contrato CT-2025/031.",
         "Fora da vigência: o contrato venceu em 30/09/2026 e não foi renovado"),
        ("12", "clima", "1560", "2026-11-10", 17980.00,
         "Fornecimento e instalação de 4 aparelhos split inverter 36.000 BTUs na sala de reuniões do 3º andar, "
         "incluindo tubulação de cobre e mão de obra.",
         "Serviço diferente do contratado: contrato é de manutenção, a nota é de compra e instalação de equipamentos"),
        ("13", "jardim", "733", "2026-11-04", 12380.00,
         "Serviços de jardinagem e manutenção das áreas verdes - competência 10/2026. Contrato CT-2026/009.",
         "Emitida para outro tomador: CNPJ da outra empresa do grupo, não o da contratante"),
        ("14", "refeicao", "2215", "2026-11-06", 33480.00,
         "Fornecimento de refeições coletivas - outubro/2026 - 698 refeições (650 contratadas + 48 extras). Contrato CT-2026/017.",
         "Valor acima do contratado: 48 refeições além do limite do contrato"),
        ("15", "refeicao", "2215", "2026-11-19", 33480.00,
         "Fornecimento de refeições coletivas - outubro/2026 - 698 refeições (650 contratadas + 48 extras). Contrato CT-2026/017.",
         "Nota duplicada (mesmo número 2215, reenviada com outra data) e valor acima"),
        ("16", "portaria", "1048", "2026-11-05", 40500.00,
         "Serviços de portaria, recepção e controle de acesso - competência 10/2026 - 5 postos. Contrato CT-2026/005.",
         "Valor acima do contratado: cobra o posto extra do aditivo 01, que venceu em 30/09/2026"),
    ]
    roteiro = []
    for pre, k, numero, emissao, valor, desc, esperado in notas:
        tom = CNPJ_ATLANTICA_FILIAL if k == "jardim" else CNPJ_ATLANTICA
        arq = SAIDA / f"{pre}-NFSe-{numero}-{k}{'-reenvio' if pre == '15' else ''}.xml"
        arq.write_bytes(nota_xml(F[k], numero, emissao, valor, desc, tomador=tom, retencao_inss=k != "clima", seq="99" if pre == "15" else pre))
        roteiro.append((arq.name, F[k]["nome"], valor, esperado))
    arq = SAIDA / "17-NFSe-388-sem-contrato.xml"
    arq.write_bytes(nota_xml(SEM_CONTRATO, "388", "2026-11-12", 27500.00,
                             "Pintura da fachada do bloco B com tinta acrílica, incluindo andaime e lavagem prévia - medição única.",
                             retencao_inss=True))
    roteiro.append((arq.name, SEM_CONTRATO["nome"], 27500.00, "Fornecedor sem contrato (crítica)"))

    linhas = [f"CASOS DE DIVERGÊNCIA (fictícios). Contratante: {TOMADOR}, CNPJ {CNPJ_ATLANTICA}.", "",
              "1) Envie os contratos e o aditivo (01 a 07) e espere terminar.",
              "2) Envie as notas (10 a 17). Toda nota deve cair em Divergências:", ""]
    linhas += [f"{a}\n    {n} · {brl(v)}\n    Esperado: {e}\n" for a, n, v, e in roteiro]
    (SAIDA / "LEIA-ME.txt").write_text("\n".join(linhas), encoding="utf-8")
    print(f"Pronto: {SAIDA}")
    for p in sorted(SAIDA.iterdir()):
        print(" ", p.name)


if __name__ == "__main__":
    main()
