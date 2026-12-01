"""Proteção dos dados antes da IA (app/protecao_ia.py).

Os testes trocam só a chamada de rede e olham o que sairia do servidor, nos quatro caminhos: imagem, texto da
página, informações da página anterior e texto usado para extrair os campos. Todos os dados são fictícios.
"""
import base64
import io
import json
import re
import uuid

import httpx
import pymupdf
import pytest
from PIL import Image, ImageDraw

from app import analise, conciliacao, db, fiscal, ia, main, ocr, originais, pipeline, protecao_ia, seed
from app.protecao_ia import FalhaProtecao, Protetor

NOME, CPF = "Maria Ficticia Silva", "123.456.789-09"
CONTRATO = ["CONTRATO DE PRESTACAO DE SERVICOS", "Instrumento: CT-2026-001", "Contratada: Limpa Ficticia ME",
            "CNPJ contratada: 11.222.333/0001-81", "Objeto: limpeza predial", "Valor mensal: R$ 10.000,00",
            "Vigencia: 01/01/2026 a 31/12/2026"]
PESSOAIS = [f"Nome: {NOME}", f"CPF: {CPF}", "RG: 12.345.678", "E-mail: maria@exemplo.com", "Telefone: (87) 99999-1234",
            "Endereco: Rua das Flores, 123", "Agencia 1234 Conta 56789-0", "CID F32"]
SEGREDOS = ["Maria", "Ficticia Silva", "123.456.789-09", "12345678909", "12.345.678", "maria@exemplo", "99999-1234",
            "Rua das Flores", "56789-0", "F32"]
TIPO = "Contrato de prestação de serviços"


# ------------------------------------------------------------------ texto
@pytest.mark.parametrize("dado", [
    "CPF 123.456.789-09", "123 456 789 09", "123.456.78909", "12345678909", "CPF123.456.789-09", "l23.4S6.789-O9",
    "123.456.\n789-09", "CPF nº 123.456.789,09", "1 2 3 4 5 6 7 8 9 0 9",
    "PIS 123.45678.90-1", "RG: 12.345.678-X", "maria.silva@exemplo.com.br", "maria @ exemplo . com",
    "(87) 99999-1234", "87999991234", "+55 87 99999 1234", "Agência: 1234", "Conta corrente nº 56789-0",
    "Chave Pix: qualquer coisa", "Endereço: Rua das Flores, 123", "RUA DAS FLORES 123", "CEP 55290-000",
    "CID F32.1", "CID-10: F32", "Diagnóstico: exemplo ficticio", "Religião: exemplo", "Filiação sindical: exemplo",
    "Data de nascimento: 01/02/1990"])
def test_texto_esconde_o_dado(dado):
    protegido = Protetor("1").texto("Pagina do contrato\n" + dado + "\nObjeto: limpeza predial")
    assert protecao_ia.RE_CODIGO.search(protegido), protegido
    sobra = protecao_ia.RE_CODIGO.sub("", protegido)
    assert not re.search(r"\d{4}", sobra), protegido
    assert not any(s in sobra for s in ("exemplo", "Flores", "FLORES", "qualquer", "F32")), protegido
    assert "limpeza predial" in protegido


@pytest.mark.parametrize("trecho", [
    "CNPJ 11.222.333/0001-81", "CPF/CNPJ: 11.222.333/0001-81", "CNPJ 11222333000181", "R$ 10.000,00", "R$ 123.456.789,09",
    "Vigencia: 01/01/2026 a 31/12/2026", "CT-10-2026-0001", "Contrato de prestacao de servicos de limpeza da praca",
    "3526 1111 2223 3300 0181 5500 1000 0000 0110 0000 0011", "Cidade: Garanhuns", "Pagina 2 de 9"])
def test_texto_mantem_o_que_a_conferencia_usa(trecho):
    assert Protetor("1").texto(trecho) == trecho


def test_nome_com_pista_some_tambem_onde_nao_tem_pista():
    t = (f"Nome: {NOME}\nCláusula: {NOME.upper()} assina este documento, e MariaFicticiaSilva concorda.\n"
         "Assina Maria Silva.\nJoão de Souza Teste, brasileiro, residente aqui.\nPRESTADOR Ana Teste Lima\nCPF 111.444.777-35")
    s = Protetor("1").texto(t)
    assert not re.search(r"(?i)maria|ficticia|silva|souza|ana teste", s), s
    assert "PRESTADOR" in s
    # A mesma pessoa tem um código só, mesmo escrita de outro jeito.
    assert len(set(re.findall(r"\[PESSOA_[0-9A-F]{8}\]", s))) == 3


def test_codigo_igual_no_mesmo_envio_e_diferente_em_outro():
    a, b, outro = Protetor("10"), Protetor("10"), Protetor("11")
    assert a.codigo("CPF", CPF) == b.codigo("CPF", "12345678909") == b.codigo("CPF", "l23.4S6.789-O9")
    assert a.codigo("CPF", CPF) != outro.codigo("CPF", CPF)
    assert "123" not in a.codigo("CPF", CPF) or len(a.codigo("CPF", CPF)) == len("[CPF_00000000]")


def test_texto_protegido_duas_vezes_nao_muda():
    uma = Protetor("1").texto("\n".join(CONTRATO + PESSOAIS))
    assert Protetor("1").texto(uma) == uma


def test_conhecidos_do_envio_somem_mesmo_sem_rotulo():
    s = Protetor("1", [("PESSOA", NOME), ("CPF", CPF)]).texto(f"O documento de {NOME} tem o numero 123-456-789/09.")
    assert "Maria" not in s and "789" not in re.sub(r"\[.*?\]", "", s)


# ------------------------------------------------------------------ imagem
def _png_de_pdf(tmp_path, linhas):
    d = pymupdf.open()
    p = d.new_page()
    for i, t in enumerate(linhas):
        p.insert_text((60, 80 + i * 34), t, fontsize=14)
    pdf, png = tmp_path / "p.pdf", tmp_path / "p.png"
    pdf.write_bytes(d.tobytes())
    _, _, texto, lidas, _ = ocr.renderizar(str(pdf), 0, "pdf", str(png))
    return str(png), texto, lidas


def _abrir(b64):
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def test_imagem_so_mostra_linhas_liberadas(tmp_path):
    png, _, linhas = _png_de_pdf(tmp_path, CONTRATO + PESSOAIS)
    # Um desenho que o OCR não leu (assinatura, foto, texto à mão) também não pode sair.
    with Image.open(png) as im:
        im = im.convert("RGB")
        ImageDraw.Draw(im).rectangle([800, 1450, 1100, 1600], fill=(200, 0, 0))
        im.save(png)
    nova = _abrir(Protetor("1").imagem(png, linhas))
    assert (200, 0, 0) not in {c for _, c in nova.getcolors(maxcolors=10_000_000)}
    lido = " ".join(ln["text"] for ln in ocr.ler_imagem(nova))
    colado = re.sub(r"\s", "", lido)
    assert "10.000,00" in colado and "11.222.333/0001-81" in colado, lido
    for s in SEGREDOS:
        assert re.sub(r"\s", "", s) not in colado, (s, lido)


def test_imagem_rotulo_e_dado_em_caixas_separadas(tmp_path):
    png, _, _ = _png_de_pdf(tmp_path, CONTRATO)
    linhas = [{"text": "Valor mensal: R$ 10.000,00", "box": [10, 10, 300, 40]},
              {"text": "Nome:", "box": [10, 60, 80, 90]}, {"text": NOME, "box": [100, 60, 300, 90]}]
    with Image.open(png) as im:
        im = Image.new("RGB", im.size, "black")
        im.save(png)
    nova = _abrir(Protetor("1").imagem(png, linhas))
    escala = nova.width / Image.open(png).width
    assert nova.getpixel((int(150 * escala), int(25 * escala))) == (0, 0, 0)      # linha liberada
    assert nova.getpixel((int(200 * escala), int(75 * escala))) != (0, 0, 0)      # nome
    assert nova.getpixel((int(600 * escala), int(600 * escala))) == (255, 255, 255)  # o que não foi lido


def test_imagem_nao_libera_linha_mal_lida(tmp_path):
    png, _, _ = _png_de_pdf(tmp_path, CONTRATO)
    assert Protetor("1").imagem(png, [{"text": "algo borrado", "box": [10, 10, 300, 40], "score": 0.3}]) is None


def test_texto_do_pdf_diferente_do_que_se_ve_impede_o_envio(tmp_path):
    """PDF com camada de texto errada: o texto diz uma coisa e a imagem mostra um CPF."""
    png, texto, linhas = _png_de_pdf(tmp_path, ["CONTRATO DE PRESTACAO DE SERVICOS", "Numero 123.456.789-09"])
    for ln in linhas:
        ln["text"] = "Clausula sem nenhum dado pessoal"
    with pytest.raises(FalhaProtecao):
        protecao_ia.proteger_pagina(png, "Clausula sem nenhum dado pessoal no texto da pagina", linhas, None)


# ------------------------------------------------------------------ última porta
def test_ultima_porta_barra_pedido_com_dado_pessoal(monkeypatch):
    chamadas = []
    monkeypatch.setenv("GEMINI_API_KEY", "g1")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: chamadas.append(1))
    with pytest.raises(FalhaProtecao) as erro:
        ia.gerar_json(f"Leia: CPF {CPF}", {"type": "object", "properties": {}})
    assert not chamadas
    assert "123" not in str(erro.value)  # a mensagem de erro não repete o dado


def test_modelos_dos_pedidos_passam_na_ultima_porta():
    protecao_ia.conferir_pedido(analise._prompt_pagina("", list(seed.TIPOS), {"tipo": TIPO}))
    for tipo in fiscal.TIPOS_FISCAIS:
        protecao_ia.conferir_pedido(fiscal._prompt_extracao(tipo, ""))


# ------------------------------------------------------------------ do envio até a rede
class Rede:
    """Grava cada pedido e responde como as IAs. falhar = provedores que recebem o pedido e respondem errado."""

    def __init__(self):
        self.pedidos, self.conf, self.falhar = [], 95, set()

    def post(self, url, headers=None, json=None, timeout=None):
        gemini = "contents" in json
        if gemini:
            partes = json["contents"][0]["parts"]
            texto = "".join(p.get("text", "") for p in partes)
            imagens = [p["inline_data"]["data"] for p in partes if "inline_data" in p]
        else:
            c = json["messages"][0]["content"]
            partes = c if isinstance(c, list) else [{"type": "text", "text": c}]
            texto = "".join(p.get("text", "") for p in partes)
            imagens = [p["image_url"]["url"].split(",", 1)[1] for p in partes if p["type"] == "image_url"]
        provedor = "gemini" if gemini else "mistral"
        pagina = "<texto_ocr>" in texto
        self.pedidos.append({"provedor": provedor, "pagina": pagina, "texto": texto, "imagens": imagens})
        codigos = re.findall(r"\[(?:PESSOA|CPF)_[0-9A-F]{8}\]", texto.split("<texto_ocr>")[-1])
        resposta = ({"tipo": TIPO, "inicia_documento": "nenhuma: esta é a primeira" in texto, "confianca": self.conf,
                     "alternativas": [], "pessoa": next((c for c in codigos if "PESSOA" in c), ""),
                     "cpf": next((c.strip("[]") for c in codigos if "CPF" in c), ""), "empresa": "Limpa Ficticia ME",
                     "sinais": [f"Cita {codigos[0]}" if codigos else "Continua"],
                     "dados_sensiveis": [{"categoria": "cpf", "trecho": codigos[0]}] if codigos else []}
                    if pagina else {"numero": "CT-2026-001", "nome_prestador": "[PESSOA_0A1B2C3D]",
                                    "cnpj_prestador": "11222333000181", "valor_mensal": "10000.00"})
        corpo = "isto nao e json" if provedor in self.falhar else globals()["json"].dumps(resposta)
        dados = ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": corpo}]}}]} if gemini
                 else {"choices": [{"finish_reason": "stop", "message": {"content": corpo}}]})

        class R:
            status_code, text = 200, ""

            def json(self):
                return dados
        return R()


@pytest.fixture
def rede(monkeypatch):
    r = Rede()
    ia._situacao.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "g1")
    monkeypatch.setenv("CONCILIA_IA_ORDEM", "gemini,mistral")
    monkeypatch.setattr(httpx, "post", r.post)
    yield r
    ia._situacao.clear()


@pytest.fixture
def ws():
    seed.semear()
    return seed.criar_cliente("Protecao " + uuid.uuid4().hex[:8])


def _pdf(*paginas):
    d = pymupdf.open()
    for linhas in paginas:
        p = d.new_page()
        for i, t in enumerate(linhas):
            p.insert_text((60, 60 + i * 30), t, fontsize=12)
    return d.tobytes()


PAGINA_2 = ["Clausulas gerais do contrato, objeto, vigencia e foro.", f"{NOME} declara estar de acordo.", "Pagina 2 de 2"]


def _processar(ws, conteudo):
    eid = pipeline.criar_envio(ws, [("doc.pdf", conteudo)], "teste", permitir_repetido=True)
    pipeline.Trabalhador().processar(db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True))
    return eid, db.q("SELECT * FROM docs WHERE envio_id=? ORDER BY pag_ini", (eid,))


def _sem_vazamento(pedidos):
    for p in pedidos:
        colado = re.sub(r"\s", "", p["texto"])
        for s in SEGREDOS:
            assert re.sub(r"\s", "", s) not in colado, (s, p["texto"][-900:])
        for img in p["imagens"]:
            lido = re.sub(r"\s", "", " ".join(ln["text"] for ln in ocr.ler_imagem(_abrir(img))))
            for s in SEGREDOS:
                assert re.sub(r"\s", "", s) not in lido, (s, lido)


def test_quatro_caminhos_protegidos(rede, ws):
    db.set_config(ws, "cpf", 0)  # desligar a máscara da tela não desliga a proteção da IA
    eid, docs = _processar(ws, _pdf(CONTRATO + PESSOAIS, PAGINA_2))
    assert [p["pagina"] for p in rede.pedidos] == [True, True, False]
    assert all(p["imagens"] for p in rede.pedidos[:2]) and not rede.pedidos[2]["imagens"]
    _sem_vazamento(rede.pedidos)

    # Página anterior: a página 2 leva só códigos, e são os mesmos da página 1.
    anterior = rede.pedidos[1]["texto"].split("Página anterior:")[1].split("<texto_ocr>")[0]
    p = Protetor(str(eid))
    assert p.codigo("PESSOA", NOME) in anterior and p.codigo("CPF", CPF) in anterior
    assert p.codigo("PESSOA", NOME) in rede.pedidos[0]["texto"]
    assert p.codigo("PESSOA", NOME) in rede.pedidos[1]["texto"].split("<texto_ocr>")[1]

    # A conferência continua com os dados certos, e nenhum código foi gravado.
    assert len(docs) == 1 and docs[0]["status"] == "confirmado"
    c = db.q("SELECT * FROM contratos WHERE ws=?", (ws,), um=True)
    assert (c["numero"], c["valor_mensal"], c["cnpj_prestador"]) == ("CT-2026-001", 10000.0, "11222333000181")
    assert c["nome_prestador"] == "Limpa Ficticia ME"
    assert docs[0]["pessoa"] is None and docs[0]["cpf"] is None  # o original fica só na parte criptografada
    original = originais.abrir("docs", docs[0])
    assert original["pessoa"] == NOME and original["cpf"] == CPF
    gravado = json.dumps([db.q("SELECT pessoa, cpf, empresa, sinais, sensiveis FROM paginas WHERE envio_id=?", (eid,)),
                          docs, c], ensure_ascii=False)
    assert not protecao_ia.tem_codigo(gravado)


def test_provedor_seguinte_tambem_recebe_so_o_protegido(rede, ws, monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "m1")
    rede.falhar = {"gemini"}
    _processar(ws, _pdf(CONTRATO + PESSOAIS))
    assert [p["provedor"] for p in rede.pedidos] == ["gemini", "mistral"] * 2
    _sem_vazamento(rede.pedidos)


def test_ler_de_novo_e_confirmacao_humana_protegidos(rede, ws):
    rede.conf = 50
    _, docs = _processar(ws, _pdf(CONTRATO + PESSOAIS, PAGINA_2))
    assert docs[0]["status"] == "revisao" and [p["pagina"] for p in rede.pedidos] == [True, True]
    main._decidir(docs[0]["id"], {"acao": "reprocessar"})
    main._decidir(docs[0]["id"], {"acao": "confirmar"})
    conciliacao.extrair_doc(docs[0]["id"])
    assert [p["pagina"] for p in rede.pedidos] == [True] * 4 + [False]
    assert all(p["imagens"] for p in rede.pedidos[:4])  # "Ler de novo" também manda a imagem (protegida)
    _sem_vazamento(rede.pedidos)


def test_dado_perto_do_limite_de_tamanho_nao_e_cortado_ao_meio(rede):
    for limite, pedir in ((6000, lambda t: analise.analisar("", t, [{"nome": TIPO, "titulos": [], "palavras": []}], None, [], True)),
                          (12000, lambda t: fiscal.extrair(TIPO, t, True))):
        for sobra in range(1, 14):
            rede.pedidos.clear()
            base = ("clausula " * 2000)[:limite - sobra - 1]
            pedir(base + " " + CPF + " fim")
            assert len(rede.pedidos) == 1
            assert not re.search(r"123\.|clausula? 1\d", rede.pedidos[0]["texto"]), sobra


# ------------------------------------------------------------------ falha segura
def test_protecao_com_erro_nao_envia_e_vai_para_revisao(rede, ws, monkeypatch):
    db.set_config(ws, "limiar", 40)  # o menor limite permitido

    def quebrar(self, t):
        raise RuntimeError(f"erro com {CPF}")
    monkeypatch.setattr(Protetor, "texto", quebrar)
    eid, docs = _processar(ws, _pdf(CONTRATO + PESSOAIS))
    assert rede.pedidos == []
    assert docs[0]["status"] == "revisao" and docs[0]["conf"] < 40
    pagina = db.q("SELECT sinais, motor, conf FROM paginas WHERE envio_id=?", (eid,), um=True)
    assert pagina["conf"] < 40  # a própria página já segura o documento, sem depender da extração dos campos
    assert pagina["motor"] == "local" and "Proteção de dados" in pagina["sinais"] and "123" not in pagina["sinais"]
    assert not db.q("SELECT 1 FROM contratos WHERE ws=?", (ws,))


def test_pagina_sem_texto_legivel_nao_vai_para_a_ia(rede, ws):
    _, docs = _processar(ws, _pdf(["oi"]))
    assert rede.pedidos == [] and docs[0]["status"] == "revisao"


def test_falha_na_extracao_devolve_o_documento_para_a_revisao(rede, ws, monkeypatch):
    def falhar(*a, **k):
        raise FalhaProtecao("teste")
    monkeypatch.setattr(protecao_ia, "proteger_texto", falhar)
    _, docs = _processar(ws, _pdf(CONTRATO))
    did = docs[0]["id"]
    assert all(p["pagina"] for p in rede.pedidos)  # o texto para extrair os campos não saiu
    assert docs[0]["status"] == "revisao" and not db.q("SELECT 1 FROM contratos WHERE ws=?", (ws,))

    # Depois que uma pessoa confirma, usa a leitura local (sem ficar voltando para a fila) e deixa o aviso.
    enviados = len(rede.pedidos)
    main._decidir(did, {"acao": "confirmar"})
    conciliacao.extrair_doc(did)
    doc = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    assert len(rede.pedidos) == enviados
    assert doc["status"] == "confirmado" and "Proteção de dados" in doc["aviso"]
    assert db.q("SELECT valor_mensal FROM contratos WHERE ws=?", (ws,), um=True)["valor_mensal"] == 10000.0


def test_ia_desligada_nao_envia_nada(rede, ws):
    db.set_config(ws, "usar_claude", 0)
    _processar(ws, _pdf(CONTRATO + PESSOAIS))
    assert rede.pedidos == []
