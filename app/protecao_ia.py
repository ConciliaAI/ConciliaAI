"""Proteção dos dados pessoais ANTES de qualquer pedido à IA.

São quatro caminhos: a imagem da página, o texto da página, as informações da página anterior e o texto
usado para extrair os campos. Tudo passa por aqui, e a proteção não depende das opções de máscara da tela.

- Texto: cada dado vira um código, como [PESSOA_3F9A1C20]. O mesmo dado tem o mesmo código dentro de um envio
  (a IA percebe que é a mesma pessoa) e outro código em outro envio. O código sai de um HMAC com o segredo do
  servidor: nenhuma tabela "código = pessoa" é guardada.
- Imagem: em vez de tapar o que é perigoso, uma imagem nova recebe só as linhas lidas e liberadas. Logotipo,
  foto, assinatura e texto que o OCR não leu ficam de fora. O OCR confere o resultado antes do envio.
- Falha segura: se a proteção não puder ser aplicada ou conferida, FalhaProtecao impede o envio.

Limite conhecido: nomes sem nenhuma pista (rótulo, CPF, qualificação) podem não ser reconhecidos. Isto reduz
os dados enviados, mas não é anonimização nem libera, sozinho, o uso de documentos reais.
"""
import base64
import hashlib
import hmac
import io
import re
import secrets

from .analise import chave_nome, norm
from .core.errors import ConciliaError, ErrorCode

MIN_TEXTO = 25          # letras e números lidos na página; com menos, não dá para saber o que há nela
MIN_SCORE = 0.6         # linha de OCR lida com menos certeza que isto não entra na imagem
MAX_LADO = 1568
RE_CODIGO = re.compile(r"\[[A-Z]+_[0-9A-F]{8}\]")


class FalhaProtecao(ConciliaError, RuntimeError):
    """A página ou o documento não pode ser enviado à IA. A mensagem nunca traz o dado encontrado."""

    default_code = ErrorCode.PROTECTION_FAILED
    default_status_code = 422


# ------------------------------------------------------------------ padrões
# O OCR troca algarismos por letras parecidas (0 e O, 1 e l, 5 e S, 8 e B).
_D = r"[\dOoIlSsB]"
_SEP = r"[\s.\-–·]{0,3}"
_LIGA = r"(?:\s*[:\-–]\s*|\s*\n\s*)"   # "Rótulo: valor" ou o valor na linha de baixo
_PALAVRA = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ'’]+"
_NOME = rf"{_PALAVRA}(?:[ \t]+(?:(?:d[aeo]s?|e|D[AEO]S?|E)[ \t]+)?{_PALAVRA}){{1,7}}"
_FIM_NOME = r"(?=\s+(?:CPF|C\.P\.F|RG|CNPJ|Nasc|NASC|Data|DATA|Matr|MATR|Cargo|CARGO)\b|[,;\n]|\s{2,}|$)"

# (categoria, regex com o dado no grupo 1, forte). "Forte" = reconhecido pelo próprio formato, sem rótulo:
# é o que se procura de novo na imagem pronta e no pedido final.
_PADROES = [
    ("CPF", re.compile(rf"(?<!\d)({_D}{{3}}{_SEP}{_D}{{3}}{_SEP}{_D}{{3}}{_SEP}{_D}{{2}})(?!\d)"), True),
    ("CPF", re.compile(rf"[Cc]\.?[Pp]\.?[Ff][^\d\n]{{0,25}}?((?:{_D}[ .\-/,]{{0,2}}){{8,10}}{_D})(?!{_D})"), True),
    ("DOC", re.compile(r"(?<!\d)(\d{3}[.\s]?\d{5}[.\s]?\d{2}[-\s]\d)(?!\d)"), True),  # PIS/PASEP/NIT
    ("DOC", re.compile(r"(?i)\b(?:RG|R\.G\.?|identidade|CTPS|carteira de trabalho|passaporte|CNH|t[ií]tulo de eleitor|"
                       r"PIS(?:/PASEP)?|NIT|matr[ií]cula)(?:\s*n[ºo°.]*)?\s*[:\-–]?\s*"
                       r"((?=[^\n]{0,16}\d)[A-Z]{0,2}[\s\-]?[\dXx][\dXx.\-/ ]{3,16})"), False),
    ("CONTATO", re.compile(r"([\w.+\-]+ ?@ ?[\w\-]+(?: ?\.[\w\-]+| \. [\w\-]+)*)"), True),
    ("CONTATO", re.compile(r"(?<!\d)((?:\+?55[\s\-]?)?(?:\(\d{2}\)[\s.\-]*|\d{2}[\s.]?)9?[\s.]?\d{4}[\s.\-]?\d{4})(?!\d)"), True),
    ("CONTATO", re.compile(r"(?<!\d)(9\d{4}[\s\-]\d{4})(?!\d)"), True),
    ("CONTATO", re.compile(r"(?i)\b(?:tel(?:efone)?|cel(?:ular)?|fone|whats(?:app)?)\.?\s*[:\-–]?\s*([\d(][\d()\s.\-]{6,18}\d)"), False),
    ("BANCO", re.compile(r"(?i)\bag(?:[êe]ncia|\.)?\s*(?:n[ºo°.]*)?\s*[:\-–]?\s*(\d{3,5}(?:-[\dxX])?)(?!\d)"), False),
    ("BANCO", re.compile(r"(?i)(?:\bconta(?:\s*(?:corrente|poupan[çc]a|banc[áa]ria|sal[áa]rio))?|\bC/C|\bCC)\s*(?:n[ºo°.]*)?\s*[:\-–]?\s*"
                         r"(\d[\d.\-xX]{3,15})"), False),
    ("BANCO", re.compile(rf"(?i)\b(?:chave\s+)?pix{_LIGA}([^\n]+)"), False),
    ("ENDERECO", re.compile(rf"(?i)\b(?:endere[çc]o(?: residencial)?|resid[êe]ncia|logradouro|bairro){_LIGA}([^\n]+)"), False),
    ("ENDERECO", re.compile(r"\b((?:Rua|RUA|Avenida|AVENIDA|Av\.?|AV\.?|Travessa|TRAVESSA|Alameda|ALAMEDA)"
                            r"(?:\s+|(?=d[aeo]s?[A-Z]))[^\n;]{3,})"), False),
    ("ENDERECO", re.compile(r"\b((?:Pra[çc]a|PRA[ÇC]A|Rodovia|RODOVIA|Estrada|ESTRADA)\s+[^\n;]{2,80}?\d[^\n;]*)"), False),
    ("ENDERECO", re.compile(r"(?<!\d)(\d{2}\.?\d{3}-\d{3})(?!\d)"), True),  # CEP
    ("SAUDE", re.compile(r"\b([Cc]\.?[Ii]\.?[Dd]\.?(?:[\s\-:]*1[01])?[\s\-:]*[A-Za-z]\s?\d{2}(?:\.?\d)?)(?!\d)"), True),
    ("SENSIVEL", re.compile(rf"(?i)\b(?:diagn[oó]stico|doen[çc]a|patologia|alergias?|medicamentos?|defici[êe]ncia|"
                            rf"tipo sangu[ií]neo|religi[ãa]o|ra[çc]a(?:/cor)?|filia[çc][ãa]o sindical|sindicato){_LIGA}([^\n]+)"), False),
    ("NASCIMENTO", re.compile(r"(?i)\b(?:data de nascimento|nascimento|nasc\.?|nascid[oa] em)\s*[:\-–]?\s*"
                              r"(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4})"), False),
    ("PESSOA", re.compile(rf"(?im)\b(?:nome(?: completo| do colaborador| da colaboradora| do empregado| da empregada|"
                          rf" do funcion[áa]rio| da funcion[áa]ria| do trabalhador| da trabalhadora| do paciente|"
                          rf" da m[ãa]e| do pai| do titular| do respons[áa]vel)?|colaborador|colaboradora|empregado|empregada|"
                          rf"funcion[áa]ri[oa]|trabalhador|trabalhadora|paciente|favorecid[oa]|titular|benefici[áa]ri[oa]|"
                          rf"representante(?: legal)?|respons[áa]vel(?: legal| t[ée]cnico)?|s[óo]ci[oa](?: administrador[a]?)?|"
                          rf"testemunha(?:\s*\d)?|procurador|procuradora|assinado por){_LIGA}([^\n,;:]{{3,80}}?){_FIM_NOME}"), False),
    ("PESSOA", re.compile(rf"({_NOME})(?=\s*,\s*(?:brasileir|estrangeir|solteir|casad|divorciad|vi[úu]v|portador|"
                          rf"nascid|residente|(?:regularmente\s+)?inscrit[oa]\s+(?:no|sob o)\s+C\.?P\.?F))"), False),
    ("PESSOA", re.compile(rf"({_NOME})(?=[\s,:()\-–]{{1,4}}(?:CPF|C\.P\.F|RG\b))"), False),
]
_CPF_SOLTO = re.compile(r"(?<!\d)(?=((?:\d[\s.\-/,]{0,2}){10}\d)(?!\d))")

# Números fiscais necessários para a conferência: não são confundidos com CPF ou telefone.
_RE_CNPJ = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}\s?/\s?\d{4}-?\d{2}(?!\d)|(?<!\d)\d{14}(?!\d)")
_RE_CHAVE = re.compile(r"(?<!\d)(?:\d{4}[ .]?){10}\d{4}(?:\d{6})?(?!\d)")
_RE_VALOR = re.compile(r"R\$\s?\d[\d.]*,\d{2}(?!\d)")
_RE_EMPRESA = re.compile(r"(?i)\b(?:ME|MEI|LTDA|S\.?/?A\.?|EIRELI|EPP)\b")

# Palavras de título: "CONTRATO DE PRESTAÇÃO DE SERVIÇOS" antes de "CPF" não é o nome de ninguém.
_TITULOS = {"contrato", "prestacao", "servico", "servicos", "nota", "fiscal", "contratada", "contratado", "contratante",
            "clausula", "dados", "prestador", "prestadora", "tomador", "tomadora", "empresa", "documento", "documentos",
            "termo", "aditivo", "empregado", "empregada", "empregador", "funcionario", "funcionaria", "colaborador",
            "colaboradora", "representante", "legal", "testemunha", "testemunhas", "nome", "pessoa", "fisica", "objeto",
            "identificacao", "assinatura", "qualificacao", "partes", "senhor", "senhora", "sr", "sra"}
_LIGACOES = {"de", "da", "do", "das", "dos", "e"}


def cpf_valido(s: str) -> bool:
    d = re.sub(r"\D", "", s)
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        dv = sum(int(x) * (n + 1 - i) for i, x in enumerate(d[:n])) * 10 % 11 % 10
        if dv != int(d[n]):
            return False
    return True


def _dobrar(texto: str) -> str:
    """Sem acento e em minúsculas, com o MESMO número de caracteres (as posições continuam valendo)."""
    return "".join((norm(c) or c)[0] for c in texto)


def _partes_nome(nome: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm(nome))


def _sem_titulo(nome: str) -> tuple[int, str] | None:
    """Tira as palavras de título do começo ("PRESTADOR Maria Silva"). Devolve (quantos caracteres pular, nome)."""
    palavras = list(re.finditer(r"\S+", nome))
    ultimo = max((i for i, p in enumerate(palavras) if norm(p.group(0)).strip(".") in _TITULOS), default=-1)
    resto = palavras[ultimo + 1:]
    while resto and norm(resto[0].group(0)) in _LIGACOES:
        resto = resto[1:]
    if len([p for p in resto if norm(p.group(0)) not in _LIGACOES]) < 2:
        return None
    return resto[0].start(), nome[resto[0].start():]


def _liberados(texto: str) -> list[tuple[int, int]]:
    from .fiscal import cnpj_valido
    saida = []
    for m in _RE_CNPJ.finditer(texto):
        if "/" in m.group(0) or cnpj_valido(m.group(0)):
            saida.append(m.span())
    return saida + [m.span() for r in (_RE_CHAVE, _RE_VALOR) for m in r.finditer(texto)]


def achar(texto: str, conhecidos=(), so_fortes: bool = False) -> list[tuple[int, int, int, str]]:
    """Dados pessoais no texto: (começo com o rótulo, começo do dado, fim, categoria), sem sobreposição."""
    if not texto:
        return []
    livres = _liberados(texto)
    achados = []

    def incluir(ini_rotulo, ini, fim, cat):
        # Um trecho que já é só código de proteção não conta de novo.
        if not re.search(r"[^\W_]", RE_CODIGO.sub("", texto[ini:fim])):
            return
        if any(a <= ini and fim <= b for a, b in livres):
            return
        achados.append((ini_rotulo, ini, fim, cat))

    for cat, padrao, forte in _PADROES:
        if so_fortes and not forte:
            continue
        for m in padrao.finditer(texto):
            ini, fim = m.span(1)
            if cat == "CPF" and sum(c.isdigit() for c in m.group(1)) < 8:
                continue  # letras parecidas com algarismos, mas é uma palavra
            if cat == "PESSOA" and m.start() == ini:  # nome sem rótulo: pode ter pego um título junto
                nome = _sem_titulo(m.group(1))
                if not nome:
                    continue
                ini += nome[0]
                incluir(ini, ini, fim, cat)
                continue
            incluir(m.start(), ini, fim, cat)
    for m in _CPF_SOLTO.finditer(texto):
        if cpf_valido(m.group(1)):
            incluir(m.start(1), m.start(1), m.end(1), "CPF")
    dobrado = _dobrar(texto)
    for cat, padrao in conhecidos:
        for m in padrao.finditer(dobrado):
            incluir(m.start(), m.start(), m.end(), cat)

    achados.sort(key=lambda a: (a[1], -a[2]))
    limpo: list[tuple[int, int, int, str]] = []
    for a in achados:
        if limpo and a[1] < limpo[-1][2]:
            u = limpo[-1]
            limpo[-1] = (min(u[0], a[0]), u[1], max(u[2], a[2]), u[3])
        else:
            limpo.append(a)
    return limpo


def conferir_pedido(pedido: str) -> None:
    """Última porta antes da rede (ia.gerar_json): o pedido inteiro não pode ter dado pessoal reconhecível."""
    if achar(pedido, so_fortes=True):
        raise FalhaProtecao("o pedido à IA ainda tinha dados pessoais")


# ------------------------------------------------------------------ proteção de um pedido
class Protetor:
    """Protege tudo o que vai num pedido. escopo = envio (o mesmo dado tem o mesmo código dentro dele).

    conhecidos: [("PESSOA", nome), ("CPF", cpf)] já identificados no envio; são escondidos mesmo sem rótulo.
    """

    def __init__(self, escopo: str = "", conhecidos=()):
        self._escopo = str(escopo) or secrets.token_hex(16)
        self._padroes: list[tuple[str, re.Pattern]] = []
        self._vistos: set[tuple[str, str]] = set()
        self._colados: dict[str, str] = {}  # nome sem espaços -> primeiro e último nome
        for cat, valor in conhecidos:
            self._aprender(cat, valor)

    def codigo(self, cat: str, valor: str | None) -> str | None:
        if not valor:
            return None
        from .auth import _segredo
        chave = chave_nome(valor)
        if cat == "CPF":
            chave = chave.translate(str.maketrans("oilsb", "01158"))  # o mesmo CPF, mesmo com letra trocada pelo OCR
        elif cat == "PESSOA":
            # "Maria Ficticia Silva" e "Maria Silva" ficam com o mesmo código: vale o primeiro e o último nome.
            uteis = [x for x in _partes_nome(valor) if x not in _LIGACOES]
            chave = uteis[0] + " " + uteis[-1] if len(uteis) > 1 else self._colados.get(chave, chave)
        h = hmac.new(_segredo(), f"protecao-ia|{self._escopo}|{cat}|{chave}".encode(), hashlib.sha256).hexdigest()
        return f"[{cat}_{h[:8].upper()}]"

    def _aprender(self, cat: str, valor: str | None):
        """Passa a esconder este dado em qualquer lugar do pedido, com ou sem rótulo."""
        valor = (valor or "").strip()
        if not valor or RE_CODIGO.search(valor):
            return
        if cat == "CPF":
            digitos = re.sub(r"\D", "", valor)
            if len(digitos) == 11 and (cat, digitos) not in self._vistos:
                self._vistos.add((cat, digitos))
                self._padroes.append((cat, re.compile(r"(?<!\d)" + r"\D{0,3}".join(digitos) + r"(?!\d)")))
        elif cat == "PESSOA":
            partes = _partes_nome(valor)
            uteis = [p for p in partes if p not in _LIGACOES]
            if _RE_EMPRESA.search(valor) or len("".join(partes)) < 7 or not any(len(p) > 2 for p in uteis):
                return
            if len(uteis) < 2 and len(partes[0]) < 10:  # uma palavra só: aceita apenas nome colado pelo OCR
                return
            if len(uteis) > 1:
                self._colados["".join(partes)] = uteis[0] + " " + uteis[-1]
            formas = [partes] + ([[uteis[0], uteis[-1]]] if len(uteis) > 2 else [])
            for forma in formas:
                if (cat, "".join(forma)) in self._vistos:
                    continue
                self._vistos.add((cat, "".join(forma)))
                self._padroes.append((cat, re.compile(r"(?<![a-z])" + r"[\s.,\-]*".join(map(re.escape, forma)) + r"(?![a-z])")))

    def preparar(self, *textos: str):
        """Aprende os nomes e CPFs dos textos originais, para escondê-los também onde aparecem sem rótulo."""
        for t in textos:
            for _, ini, fim, cat in achar(t or ""):
                if cat in ("PESSOA", "CPF"):
                    self._aprender(cat, t[ini:fim])

    def texto(self, t: str) -> str:
        """O texto inteiro com os dados trocados por códigos. Corte (limite de tamanho) só depois disto."""
        t = t or ""
        self.preparar(t)
        for _ in range(5):
            achados = achar(t, self._padroes)
            if not achados:
                return t
            partes, pos = [], 0
            for _, ini, fim, cat in achados:
                partes += [t[pos:ini], self.codigo(cat, t[ini:fim])]
                pos = fim
            t = "".join(partes) + t[pos:]
        raise FalhaProtecao("ainda havia dados pessoais no texto")

    def anterior(self, ant: dict | None) -> dict | None:
        """Informações da página anterior com a pessoa e o CPF em código."""
        if not ant:
            return None
        return {"tipo": ant.get("tipo"), "pessoa": self.codigo("PESSOA", ant.get("pessoa")),
                "cpf": self.codigo("CPF", ant.get("cpf"))}

    def imagem(self, png, linhas: list[dict] | None) -> str | None:
        """PNG (base64) só com as linhas lidas e liberadas. None = nenhuma linha liberada: o pedido vai sem imagem."""
        from PIL import Image, ImageDraw

        linhas = [ln for ln in linhas or [] if ln.get("text") and len(ln.get("box") or []) == 4]
        if not linhas:
            return None
        junto, faixas = "", []
        for ln in linhas:
            faixas.append((len(junto), len(junto) + len(ln["text"])))
            junto += ln["text"] + "\n"
        self.preparar(junto)
        achados = achar(junto, self._padroes)
        # A linha inteira sai (o rótulo também): a posição de cada letra dentro da linha é só uma estimativa.
        liberada = [not any(a < fim and ini < b for a, _, b, _ in achados)
                    and float(ln.get("score", 1)) >= MIN_SCORE
                    for ln, (ini, fim) in zip(linhas, faixas)]
        if not any(liberada):
            return None
        with Image.open(png) as aberta:
            original = aberta.convert("RGB")
        nova = Image.new("RGB", original.size, "white")

        def caixa(ln, folga=0):
            x0, y0, x1, y1 = (int(v) for v in ln["box"])
            x0, y0 = max(0, x0 - folga), max(0, y0 - folga)
            x1, y1 = min(original.width, x1 + folga), min(original.height, y1 + folga)
            return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None

        for ln, ok in zip(linhas, liberada):
            if ok and (c := caixa(ln)):
                nova.paste(original.crop(c), c[:2])
        # As linhas retiradas são cobertas por último: uma caixa vizinha pode ter trazido um pedaço delas.
        d = ImageDraw.Draw(nova)
        for ln, ok in zip(linhas, liberada):
            if not ok and (c := caixa(ln, 3)):
                d.rectangle(c, fill=(225, 229, 238))
        self._conferir_imagem(nova)
        nova.thumbnail((MAX_LADO, MAX_LADO))
        buf = io.BytesIO()
        nova.save(buf, "PNG")
        return base64.standard_b64encode(buf.getvalue()).decode()

    def _conferir_imagem(self, im):
        """Lê a imagem pronta com o OCR local: pega caixa deslocada e PDF cujo texto não bate com o que se vê."""
        from . import ocr
        lido = "\n".join(ln["text"] for ln in ocr.ler_imagem(im))
        if achar(lido, self._padroes, so_fortes=True):
            raise FalhaProtecao("ainda havia dados pessoais na imagem")


def conhecidos_do_envio(envio_id) -> list[tuple[str, str]]:
    """Pessoas e CPFs já identificados nas páginas do envio (ficam só no nosso banco)."""
    from . import db, originais
    saida = []
    for r in originais.abrir("paginas", db.q("SELECT id, pessoa, cpf, privado FROM paginas WHERE envio_id=?", (envio_id,))):
        saida += [(cat, v) for cat, v in (("PESSOA", r["pessoa"]), ("CPF", r["cpf"])) if v]
    return list(dict.fromkeys(saida))


def proteger_pagina(png, texto: str, linhas, anterior: dict | None, escopo: str = "", conhecidos=()) -> dict:
    """Caminhos 1, 2 e 3. Devolve {"texto", "imagem", "anterior"} prontos para o pedido, ou levanta FalhaProtecao."""
    if sum(c.isalnum() for c in texto or "") < MIN_TEXTO:
        raise FalhaProtecao("a página não tem texto legível suficiente para ser conferida")
    try:
        conhecidos = list(conhecidos)
        if anterior:
            conhecidos += [("PESSOA", anterior.get("pessoa")), ("CPF", anterior.get("cpf"))]
        p = Protetor(escopo, conhecidos)
        p.preparar(texto, "\n".join(ln.get("text") or "" for ln in linhas or []))
        return {"texto": p.texto(texto), "imagem": p.imagem(png, linhas), "anterior": p.anterior(anterior)}
    except FalhaProtecao:
        raise
    except Exception as erro:  # qualquer erro aqui impede o envio
        raise FalhaProtecao(f"a proteção não pôde ser aplicada ({type(erro).__name__})") from None


def proteger_texto(texto: str, escopo: str = "", conhecidos=()) -> str:
    """Caminho 4: o texto usado para extrair os campos."""
    try:
        return Protetor(escopo, conhecidos).texto(texto)
    except FalhaProtecao:
        raise
    except Exception as erro:
        raise FalhaProtecao(f"a proteção não pôde ser aplicada ({type(erro).__name__})") from None


def tem_codigo(valor) -> bool:
    """A IA às vezes devolve o código sem os colchetes."""
    return bool(re.search(r"\b[A-Z]+_[0-9A-F]{8}\b", str(valor or "")))
