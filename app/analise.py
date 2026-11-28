"""Decide, página a página: tipo do documento, se começa um documento novo e a confiança.

Motores:
- local: regras e palavras-chave sobre o texto lido (funciona sem internet e sem chave);
- IA: lê a imagem e o texto juntos. Várias IAs gratuitas em rodízio (app/ia.py): quando uma acaba a cota,
  a próxima assume. Planos gratuitos: só documentos de teste.
Se a IA falhar, a página cai no motor local e isso fica registrado nos sinais.
"""
import base64
import io
import json
import re
import unicodedata

from PIL import Image

from . import config


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


RE_CPF = re.compile(r"\b(\d{3}\.\d{3}\.\d{3}-\d{2})\b")
RE_PESSOA = re.compile(r"(?im)^\s*(?:nome(?: do colaborador| do empregado| do funcion[aá]rio)?|colaborador|empregado|funcion[aá]rio|trabalhador|paciente|favorecido)\s*[:\-]\s*([A-ZÀ-Ü][A-Za-zÀ-ü.' ]{3,60})")
RE_EMPRESA_NOME = re.compile(r"(?i)\b(ME|LTDA|S\.?A\.?|EIRELI|EPP)\b")


def chave_nome(s: str) -> str:
    """Nome sem acento, pontuação e espaços: junta grafias diferentes (texto do PDF e do OCR)."""
    return re.sub(r"[^a-z0-9]", "", norm(s or ""))
RE_EMPRESA = re.compile(r"(?im)(?:empresa(?: contratada)?|empregador|raz[aã]o social|contratada)\s*[:\-]\s*([^\n]{3,70}?)(?:\s{2,}|\s+CNPJ|$)")
RE_PAG = re.compile(r"(?i)\b(?:p[aá]gina|p[aá]g\.?|folha|fls?\.?)\s*(\d{1,3})\s*(?:de|/)\s*(\d{1,3})\b")


def limpar_ocr(texto: str) -> str:
    """O OCR às vezes troca espaço por ponto ("Pedro.Henrique", "ME.CNPJ")."""
    t = re.sub(r"(?<=[A-Za-zÀ-ü])[.\-](?=[A-Za-zÀ-ü]{2})", " ", texto or "")
    return re.sub(r"[ \t]*:[ \t.:;,]*", ": ", t)


def extrair_basico(texto: str):
    texto = limpar_ocr(texto)
    cpf = RE_CPF.search(texto or "")
    pes = RE_PESSOA.search(texto or "")
    emp = RE_EMPRESA.search(texto or "")
    pag = RE_PAG.search(texto or "")
    return {
        "cpf": cpf.group(1) if cpf else None,
        "pessoa": " ".join(pes.group(1).split()).strip(" .") if pes else None,
        "empresa": " ".join(emp.group(1).split()).strip(" .:;,-") if emp else None,
        "pag": (int(pag.group(1)), int(pag.group(2))) if pag else None,
    }


def palavras(texto: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", norm(texto))}


# ---------------------------------------------------------------- motor local
def analisar_local(texto: str, tipos: list[dict], anterior: dict | None, exemplos: list[dict]) -> dict:
    t = norm(texto)
    topo = t[: max(300, len(t) // 4)]
    pal = palavras(texto)
    pontos = []
    for tp in tipos:
        s, titulo = 0.0, False
        for k in tp["titulos"]:
            if norm(k) in topo:
                s += 4
                titulo = True
            elif norm(k) in t:
                s += 1.5
        for k in tp["palavras"]:
            if norm(k) in t:
                s += 1
        pontos.append([tp["nome"], s, titulo])
    for ex in exemplos:
        ep = set(json.loads(ex["palavras"]))
        if ep and pal:
            jac = len(ep & pal) / len(ep | pal)
            if jac > 0.35:
                for p in pontos:
                    if p[0] == ex["tipo"]:
                        p[1] += 5 * jac
    pontos.sort(key=lambda p: -p[1])
    melhor, segundo = pontos[0], pontos[1] if len(pontos) > 1 else ["", 0, False]
    b = extrair_basico(texto)
    sinais = []
    qualidade = len(t.strip())

    if melhor[1] <= 0:
        tipo, conf = "Não identificado", 30
        sinais.append("Texto: nenhuma palavra típica de um tipo conhecido")
    else:
        tipo = melhor[0]
        margem = melhor[1] - segundo[1]
        conf = 58 + 9 * margem + (12 if melhor[2] else 0)
        if melhor[2]:
            sinais.append(f"Texto: título de “{tipo}” no topo da página")
        else:
            sinais.append(f"Texto: palavras típicas de “{tipo}”, sem título claro")
        if margem < 1.5 and segundo[1] > 0:
            sinais.append(f"Dúvida: também parece “{segundo[0]}”")
    if qualidade < 120:
        conf -= 22
        sinais.append("Imagem: pouco texto legível na página")

    inicio = anterior is None
    if anterior is None:
        sinais.append("Primeira página do envio")
    elif b["pag"]:
        inicio = b["pag"][0] == 1
        sinais.append(f"Numeração: “{b['pag'][0]} de {b['pag'][1]}”")
        if not inicio:
            if anterior.get("tipo") and tipo != anterior["tipo"]:
                tipo = anterior["tipo"]
                sinais.append("Continua o documento anterior pela numeração")
            conf = max(conf, 88)
        if not inicio and b["cpf"] and anterior.get("cpf") and b["cpf"] != anterior["cpf"]:
            conf -= 25
            sinais.append("Conflito: a numeração continua, mas o CPF mudou")
    else:
        if melhor[2]:
            inicio = True
        elif tipo != anterior.get("tipo") and melhor[1] > 0:
            inicio = True
            sinais.append("Tipo diferente da página anterior")
        if b["cpf"] and anterior.get("cpf") and b["cpf"] != anterior["cpf"]:
            inicio = True
            sinais.append("Pessoa: CPF diferente da página anterior")
        if not inicio:
            if tipo == "Não identificado":
                tipo, conf = anterior.get("tipo") or tipo, 62
            sinais.append("Continua o documento anterior (sem novo título nem nova numeração)")

    total = sum(max(p[1], 0) for p in pontos[:3]) or 1
    candidatos = [[p[0], round(100 * max(p[1], 0) / total)] for p in pontos[:3] if p[1] > 0]
    return {
        "tipo": tipo, "conf": int(max(15, min(99, conf))), "inicio": bool(inicio), "sinais": sinais,
        "candidatos": candidatos, "pessoa": b["pessoa"], "cpf": b["cpf"], "empresa": b["empresa"],
        "sensiveis": [], "motor": "local",
    }


# --------------------------------------------------------------- motor IA
def _schema(nomes: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "tipo": {"type": "string", "enum": nomes + ["Não identificado"]},
            "inicia_documento": {"type": "boolean"},
            "confianca": {"type": "integer"},
            "alternativas": {"type": "array", "items": {"type": "string", "enum": nomes + ["Não identificado"]}},
            "pessoa": {"type": "string"},
            "cpf": {"type": "string"},
            "empresa": {"type": "string"},
            "sinais": {"type": "array", "items": {"type": "string"}},
            "dados_sensiveis": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "categoria": {"type": "string", "enum": ["cpf", "banco", "saude", "endereco", "contato"]},
                    "trecho": {"type": "string"},
                },
                "required": ["categoria", "trecho"], "additionalProperties": False}},
        },
        "required": ["tipo", "inicia_documento", "confianca", "alternativas", "pessoa", "cpf", "empresa",
                     "sinais", "dados_sensiveis"],
        "additionalProperties": False,
    }


USOS: list[dict] = []  # tokens cobrados em cada chamada (para medir custo real; ferramentas/medir_custo_ia.py)


def _imagem_b64(png: str) -> str:
    with Image.open(png) as im:
        im = im.convert("RGB")
        im.thumbnail((1568, 1568))
        buf = io.BytesIO()
        im.save(buf, "PNG")
    return base64.standard_b64encode(buf.getvalue()).decode()


def _prompt_pagina(texto: str, nomes: list[str], anterior: dict | None) -> str:
    ant = ("nenhuma: esta é a primeira página do envio" if not anterior else
           f"tipo “{anterior.get('tipo')}”, pessoa “{anterior.get('pessoa') or '-'}”, CPF “{anterior.get('cpf') or '-'}”")
    return f"""Você analisa uma página de um lote de documentos de fornecedores terceirizados: notas fiscais de serviço (NFS-e/DANFSe), contratos de prestação de serviços, aditivos, medições e comprovantes. O lote vem misturado: vários documentos em sequência, fora de ordem, às vezes digitalizados ou fotografados.

Olhe a imagem e o texto lido pelo OCR (que pode ter erros) e decida:
1. tipo: qual destes tipos é esta página: {", ".join(nomes)}. Use "Não identificado" se nenhum servir.
2. inicia_documento: true se esta página começa um documento novo; false se continua o documento da página anterior. Use o visual (cabeçalho, logotipo, carimbos, assinaturas, layout), a numeração ("1 de 2") e mudanças de fornecedor, CNPJ ou número do documento.
3. confianca: de 0 a 100, calibrada. Fique abaixo de 75 sempre que houver dúvida real sobre o tipo ou sobre onde o documento começa.
4. alternativas: até 2 outros tipos plausíveis.
5. pessoa, cpf, empresa: pessoa física e CPF citados (se houver) e a empresa prestadora/contratada; texto vazio se não houver.
6. sinais: 1 a 3 frases curtas em português explicando o que você observou (ex.: "Imagem: carimbo diferente da página anterior").
7. dados_sensiveis: trechos copiados exatamente como estão no texto do OCR com CPF/RG, dados bancários, dados de saúde (CID, diagnóstico), endereço ou contato pessoal.

Página anterior: {ant}.

<texto_ocr>
{(texto or '')[:6000]}
</texto_ocr>"""


def _resultado_ia(dados: dict, anterior: dict | None, nomes: list[str], motor: str, rotulo: str) -> dict:
    validos = set(nomes) | {"Não identificado"}
    tipo = dados.get("tipo") if dados.get("tipo") in validos else "Não identificado"
    conf = int(max(0, min(100, dados.get("confianca") or 0)))
    alts = [a for a in (dados.get("alternativas") or [])[:2] if a != tipo and a in validos]
    cands = [[tipo, conf]] + [[a, max(1, (100 - conf) // 2)] for a in alts]
    return {
        "tipo": tipo, "conf": conf, "inicio": bool(dados.get("inicia_documento")) or anterior is None,
        "sinais": [f"{rotulo}: " + str(s) for s in (dados.get("sinais") or [])[:3]],
        "candidatos": cands, "pessoa": dados.get("pessoa") or None, "cpf": dados.get("cpf") or None,
        "empresa": dados.get("empresa") or None, "sensiveis": dados.get("dados_sensiveis") or [], "motor": motor,
    }


def analisar_ia(png: str, texto: str, tipos: list[dict], anterior: dict | None) -> dict:
    """Pergunta à primeira IA disponível do rodízio (app/ia.py)."""
    from . import ia

    nomes = [t["nome"] for t in tipos]
    dados, provedor = ia.gerar_json(_prompt_pagina(texto, nomes, anterior), _schema(nomes), _imagem_b64(png))
    p = ia.PROVEDORES[provedor]
    return _resultado_ia(dados, anterior, nomes, provedor, p["rotulo"] + (" (imagem + texto)" if p["visao"] else " (texto)"))


def _analisar_com_ia(png, texto, tipos, anterior):
    """(resultado, None) ou (None, aviso) quando nenhuma IA do rodízio conseguiu."""
    from . import ia
    try:
        return analisar_ia(png, texto, tipos, anterior), None
    except ia.SemIA as e:
        return None, f"Nenhuma IA disponível agora ({e}); usada a leitura local"
    except Exception as e:  # resposta fora do esperado
        return None, f"A IA não concluiu ({e}); usada a leitura local"


def analisar(png, texto, tipos, anterior, exemplos, usar_claude: bool) -> dict:
    """usar_claude é o interruptor "usar IA" do workspace (nome antigo mantido no banco)."""
    if usar_claude and config.ia_configurada():
        r, aviso = _analisar_com_ia(png, texto, tipos, anterior)
        if r:
            return r
        r = analisar_local(texto, tipos, anterior, exemplos)
        r["sinais"].insert(0, aviso)
        return r
    return analisar_local(texto, tipos, anterior, exemplos)
