"""Criptografia dos dados guardados, cópia protegida e acesso ao original. Só dados fictícios."""
import io
import json
import zipfile

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import anonimizar, arquivos, auth, cofre, config, db, originais, pipeline, seed
from app.main import app
from scripts import criptografar_dados, preparar_chave
from tests.test_api import CNPJ, entrar, esperar, nota_xml
from tests.test_parsers_fiscais import xml_nfe

CPF, NOME, EMAIL = "111.444.777-35", "Beatriz Ficticia Moura", "beatriz.ficticia@exemplo.com"
SEGREDOS = (CPF, "Beatriz", EMAIL, "98888-7777")
CONTRATO = f"""CONTRATO DE PRESTACAO DE SERVICOS
Instrumento: CTR-COFRE
Contratada: Servicos Cofre Ltda
CNPJ: {CNPJ}
Objeto: limpeza e conservacao predial
Valor mensal: R$ 4.000,00
Vigencia: 01/01/2026 a 31/12/2026
Nome: {NOME}
CPF: {CPF}
E-mail: {EMAIL}
Telefone: (87) 98888-7777
Pagina 1 de 1"""


def _pdf(texto=CONTRATO):
    with fitz.open() as d:
        d.new_page().insert_text((50, 60), texto, fontsize=11)
        return d.tobytes()


@pytest.fixture(scope="module")
def ws():
    seed.semear()
    auth.criar_usuarios_padrao()
    return seed.criar_cliente("Cliente do Cofre", "", None, conta_id=auth.CONTA_DEMO)


@pytest.fixture(scope="module")
def cliente(ws):
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def doc(cliente, ws):
    entrar(cliente, "operador")
    r = cliente.post(f"/api/ws/{ws}/envios", files=[("arquivos", ("contrato.pdf", _pdf(), "application/pdf"))])
    e = esperar(cliente, r.json()["id"])
    assert e["envio"]["status"] == "concluido", e
    return {**e["docs"][0], "pagina": e["paginas"][0]["id"]}


@pytest.fixture(scope="module")
def nota(cliente, ws):
    entrar(cliente, "operador")
    xml = nota_xml("9901", CNPJ, "4000.00")
    assert cliente.post(f"/api/ws/{ws}/envios", files=[("arquivos", ("n.xml", xml, "application/xml"))]).status_code == 200
    return next(n for n in cliente.get(f"/api/ws/{ws}/notas").json() if n["numero"] == "9901"), xml


# ------------------------------------------------------------------ cofre
def test_vai_e_volta_e_o_mesmo_texto_nunca_fica_igual():
    a, b = cofre.cifrar(CPF.encode(), "x"), cofre.cifrar(CPF.encode(), "x")
    assert a != b and CPF.encode() not in a
    assert cofre.decifrar(a, "x").decode() == CPF


@pytest.mark.parametrize("posicao", [len(cofre.MAGICO) + cofre._ID, cofre._CABECALHO, -1])
def test_conteudo_alterado_nao_abre(posicao):
    c = bytearray(cofre.cifrar(b"conteudo", "x"))
    c[posicao] ^= 1
    with pytest.raises(cofre.ErroCofre):
        cofre.decifrar(bytes(c), "x")


def test_conteudo_de_outro_registro_ou_cortado_nao_abre():
    c = cofre.cifrar(b"conteudo", "docs:1")
    for ruim, contexto in ((c, "docs:2"), (c[:20], "docs:1"), (b"aberto", "docs:1")):
        with pytest.raises(cofre.ErroCofre):
            cofre.decifrar(ruim, contexto)


def test_chave_errada_invalida_ou_ausente(monkeypatch):
    c = cofre.cifrar(CPF.encode(), "x")
    for valor in (cofre.nova_chave(), "curta", "não é base64", " "):
        monkeypatch.setenv(cofre.VARIAVEL, valor)
        with pytest.raises(cofre.ErroCofre) as erro:
            cofre.decifrar(c, "x")
        assert CPF not in str(erro.value) and (not valor.strip() or valor not in str(erro.value))


def test_sistema_nao_abre_com_outra_chave_nem_sem_chave(cliente, monkeypatch):
    for valor in (cofre.nova_chave(), " "):
        monkeypatch.setenv(cofre.VARIAVEL, valor)
        with pytest.raises(cofre.ErroCofre):
            originais.conferir_chave()


# ------------------------------------------------------------------ o que fica guardado
def _tudo_do_banco():
    return "\n".join(json.dumps(db.q(f"SELECT * FROM {t}"), ensure_ascii=False, default=str)
                     for t in ("paginas", "docs", "notas", "documentos_fiscais", "busca", "exemplos", "contratos",
                               "fornecedores", "eventos", "divergencias", "trilha"))


def test_banco_so_tem_a_copia_protegida(doc):
    guardado = _tudo_do_banco()
    assert not [s for s in SEGREDOS if s in guardado]
    p = db.q("SELECT * FROM paginas WHERE id=?", (doc["pagina"],), um=True)
    assert p["privado"] and p["linhas"] is None and p["pessoa"] is None and p["cpf"] is None
    assert "⟦CPF/RG protegido⟧" in p["texto"] and "R$ 4.000,00" in p["texto"] and CNPJ in p["texto"]
    aberta = originais.abrir("paginas", p)
    assert CPF in aberta["texto"] and aberta["cpf"] == CPF and json.loads(aberta["linhas"])


def test_arquivos_do_envio_da_pagina_e_da_miniatura_ficam_criptografados(cliente, doc):
    entrar(cliente, "operador")
    assert cliente.get(f"/api/paginas/{doc['pagina']}/imagem?largura=321").status_code == 200
    p = db.q("SELECT img, arquivo FROM paginas WHERE id=?", (doc["pagina"],), um=True)
    minis = list((config.DADOS / "miniaturas").glob(f"{doc['pagina']}_321_*.jpg"))
    assert minis
    for arq in (arquivos.caminho_local(p["img"]), arquivos.caminho_local(p["arquivo"]), *minis):
        bruto = arq.read_bytes()
        assert cofre.cifrado(bruto) and b"%PDF" not in bruto and b"PNG" not in bruto[:40]
    assert arquivos.ler(p["arquivo"]).startswith(b"%PDF")
    assert arquivos.ler(p["img"]).startswith(b"\x89PNG")
    assert not list(config.DADOS.rglob("*.parcial"))


def test_arquivo_trocado_por_outro_nao_abre(tmp_path):
    arquivos.gravar(tmp_path / "a.bin", b"A")
    (tmp_path / "b.bin").write_bytes((tmp_path / "a.bin").read_bytes())
    assert arquivos.ler(tmp_path / "a.bin") == b"A"
    with pytest.raises(cofre.ErroCofre):
        arquivos.ler(tmp_path / "b.bin")


def test_zip_e_arquivos_de_dentro_ficam_criptografados(cliente, ws):
    entrar(cliente, "operador")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("dentro.xml", nota_xml("9902", CNPJ, "4000.00"))
    r = cliente.post(f"/api/ws/{ws}/envios", files=[("arquivos", ("l.zip", buf.getvalue(), "application/zip"))])
    assert r.json()["status"] == "concluido", r.text
    gravados = list((config.ENVIOS / str(r.json()["id"])).iterdir())
    assert len(gravados) == 2 and all(cofre.cifrado(a.read_bytes()) for a in gravados)


def test_storage_so_recebe_criptografado(monkeypatch):
    """Nem um arquivo antigo, ainda aberto no disco, sobe aberto."""
    enviados = []

    class R:
        status_code, text = 200, ""
    monkeypatch.setattr(arquivos, "_requisicao", lambda m, c, **kw: enviados.append(kw.get("content")) or R())
    (config.PAGINAS / "antiga.png").write_bytes(b"aberto")
    try:
        assert arquivos._subir(config.PAGINAS / "antiga.png", "paginas/antiga.png")
    finally:
        (config.PAGINAS / "antiga.png").unlink()
    assert cofre.cifrado(enviados[-1]) and cofre.decifrar(enviados[-1], "arquivo:paginas/antiga.png") == b"aberto"


# ------------------------------------------------------------------ o que aparece
def test_tela_busca_e_pdf_mostram_so_a_copia_protegida(cliente, ws, doc):
    entrar(cliente, "operador")
    respostas = [cliente.get(u).text for u in (
        f"/api/docs/{doc['id']}", f"/api/ws/{ws}/documentos", f"/api/ws/{ws}/pendencias",
        f"/api/envios/{doc['envio_id']}", f"/api/ws/{ws}/contratos", f"/api/ws/{ws}/busca?q=limpeza",
        f"/api/ws/{ws}/fornecedores")]
    with fitz.open(stream=cliente.get(f"/api/docs/{doc['id']}/pdf").content, filetype="pdf") as pdf:
        respostas.append("".join(p.get_text() for p in pdf))
    for r in respostas:
        assert not [s for s in SEGREDOS if s in r]
        assert '"privado"' not in r
    assert "nome protegido" in respostas[0]


def test_tarja_cobre_o_valor_na_linha_de_baixo_do_rotulo():
    buf = io.BytesIO()
    Image.new("RGB", (400, 120), "white").save(buf, "PNG")
    linhas = [{"text": "Nome:", "box": [10, 10, 100, 40]}, {"text": NOME, "box": [10, 60, 390, 90]}]
    im = anonimizar.mascarar_imagem(io.BytesIO(buf.getvalue()), linhas, anonimizar.TODAS)
    assert im.getpixel((200, 75)) == (15, 30, 61) and im.getpixel((60, 25)) == (255, 255, 255)
    assert "Beatriz" not in "".join(anonimizar.mascarar_linhas(linhas, anonimizar.TODAS))


def test_mascarar_de_novo_nao_muda_nada_e_numeros_fiscais_continuam():
    uma = originais.mascarar(CONTRATO)
    assert originais.mascarar(uma) == uma
    assert all(v in uma for v in (CNPJ, "R$ 4.000,00", "01/01/2026", "CTR-COFRE", "Servicos Cofre Ltda"))


def test_protecao_nao_pode_ser_desligada(cliente, ws, doc):
    entrar(cliente, "admin")
    db.set_config(ws, "cpf", "0")  # valor deixado por uma versão antiga
    r = cliente.post(f"/api/ws/{ws}/config", json={"cpf": False, "contato": False}).json()
    assert r["cpf"] == r["contato"] == "1"
    assert CPF not in cliente.get(f"/api/docs/{doc['id']}").text


def test_mei_nao_mostra_o_cpf_no_nome_da_empresa():
    c = originais.campos_visiveis({"nome_prestador": "BEATRIZ MOURA 11144477735", "cnpj_prestador": "12345678000195",
                                   "numero": "12345678901"})
    assert "11144477735" not in c["nome_prestador"] and c["numero"] == "12345678901"


# ------------------------------------------------------------------ quem vê o original
def _acessos():
    return db.q("SELECT * FROM acessos ORDER BY id")


def test_xml_exige_revisor_e_motivo_e_fica_registrado(cliente, ws, nota):
    n, xml = nota
    url, antes = f"/api/notas/{n['id']}/xml", len(_acessos())
    entrar(cliente, "operador")
    assert cliente.get(url).status_code in (404, 405)  # o download direto deixou de existir
    assert cliente.post(url, json={"motivo": "Conferir a nota"}).status_code == 403
    assert "privado" not in cliente.get(f"/api/notas/{n['id']}").json()
    assert cliente.get(f"/api/notas/{n['id']}").json()["tem_xml"] is True
    entrar(cliente, "revisor")
    for motivo in ("", "   ", None, 12345, ["lista"]):
        assert cliente.post(url, json={"motivo": motivo}).status_code == 400
    assert len(_acessos()) == antes
    r = cliente.post(url, json={"motivo": "Conferir a nota"})
    assert r.status_code == 200 and r.content.decode() == xml.decode() and r.headers["cache-control"] == "no-store"
    a = _acessos()[-1]
    assert (a["login"], a["recurso"], a["motivo"]) == ("revisor", f"xml da nota:{n['id']}", "Conferir a nota")
    assert len(_acessos()) == antes + 1
    csv = cliente.get(f"/api/ws/{ws}/relatorio.csv", params={"tipo": "acessos"}).text
    assert f"xml da nota:{n['id']}" in csv and "revisor" in csv


def test_documento_original_so_com_motivo_e_so_para_quem_pediu(cliente, doc):
    url = f"/api/paginas/{doc['pagina']}/imagem?revelar=1"
    entrar(cliente, "operador")
    assert cliente.post(f"/api/docs/{doc['id']}/revelar", json={"motivo": "Quero ver"}).status_code == 403
    assert cliente.get(url).status_code == 403
    entrar(cliente, "revisor")
    assert cliente.get(url).status_code == 403
    r = cliente.post(f"/api/docs/{doc['id']}/revelar", json={"motivo": "Conferir assinatura"})
    assert CPF in r.json()["texto"] and r.json()["cpf"] == CPF and r.headers["cache-control"] == "no-store"
    img = cliente.get(url)
    assert img.status_code == 200 and img.headers["cache-control"] == "no-store"
    # Outra pessoa, mesmo com o mesmo nome, precisa informar o próprio motivo.
    nome = db.q("SELECT nome FROM usuarios WHERE usuario='revisor'", um=True)["nome"]
    auth.criar_usuario(auth.CONTA_DEMO, "revisor.igual", nome, "senha-ficticia-1", "revisor")
    cliente.post("/api/login", json={"usuario": "revisor.igual", "senha": "senha-ficticia-1"})
    assert cliente.get(url).status_code == 403


def test_liberacao_da_imagem_vence(cliente, doc):
    entrar(cliente, "revisor")
    cliente.post(f"/api/docs/{doc['id']}/revelar", json={"motivo": "Conferir assinatura"})
    db.x("UPDATE acessos SET quando='2020-01-01 00:00:00' WHERE recurso=?", (f"documento:{doc['id']}",))
    assert cliente.get(f"/api/paginas/{doc['pagina']}/imagem?revelar=1").status_code == 403


def _outra_empresa():
    c = TestClient(app)
    cid = seed.criar_conta("Outra Empresa do Cofre")
    login = f"outra.{cid}"[:50].lower().replace("_", "-")
    auth.criar_usuario(cid, login, "Pessoa de Fora", "senha-ficticia-2", "admin")
    assert c.post("/api/login", json={"usuario": login, "senha": "senha-ficticia-2"}).status_code == 200
    return c


@pytest.mark.parametrize("formato", ["{}", "%2B{}", "%20{}", "0_{}"])
def test_outra_empresa_nao_abre_nenhum_original(cliente, ws, doc, nota, formato):
    """Vale para qualquer forma de escrever o número no endereço."""
    entrar(cliente, "operador")
    xml = xml_nfe("55").replace(b"VENDA", b"VENDA COFRE " + formato.encode().hex().encode())
    cliente.post(f"/api/ws/{ws}/envios", files=[("arquivos", ("f.xml", xml, "application/xml"))])
    fid = db.q("SELECT id FROM documentos_fiscais WHERE ws=? ORDER BY id DESC", (ws,), um=True)["id"]
    fora, antes = _outra_empresa(), len(_acessos())
    motivo = {"motivo": "Tentativa de fora"}
    for r in (fora.post(f"/api/docs/{formato.format(doc['id'])}/revelar", json=motivo),
              fora.post(f"/api/notas/{formato.format(nota[0]['id'])}/xml", json=motivo),
              fora.post(f"/api/documentos-fiscais/{formato.format(fid)}/revelar", json=motivo),
              fora.get(f"/api/paginas/{formato.format(doc['pagina'])}/imagem"),
              fora.get(f"/api/paginas/{formato.format(doc['pagina'])}/imagem?revelar=1")):
        assert r.status_code in (404, 422), r.text
        assert not [s for s in SEGREDOS if s in r.text]
    assert len(_acessos()) == antes


def test_nota_de_pessoa_fisica_sai_protegida_e_o_original_exige_motivo(cliente, ws):
    dados = {"campos": {"emitente": {"cnpj": "12345678000195", "cpf": None, "nome": "Loja Ltda"},
                        "destinatario": {"cnpj": None, "cpf": "11144477735", "nome": NOME,
                                         "endereco": {"logradouro": "Rua Ficticia", "numero": "10", "cep": "55290000",
                                                      "municipio": "Garanhuns"}},
                        "qr_code": "https://exemplo.gov.br/qr?cDest=11144477735&v=1",
                        "informacoes_complementares": f"Falar com {EMAIL}", "valor_total": "20.00",
                        "chave_acesso": "1" * 44},
             "itens": [{"codigo": "P01", "descricao": "Produto"}],
             "proveniencia": {"destinatario.cpf": {"valor_original": "11144477735", "caminho_xml": "//dest/CPF"},
                              "destinatario.nome": {"valor_original": NOME, "caminho_xml": "//dest/xNome"},
                              "emitente.nome": {"valor_original": "Loja Ltda", "caminho_xml": "//emit/xNome"}}}
    visivel = originais.fiscal_visivel(dados)
    texto = json.dumps(visivel, ensure_ascii=False)
    assert not [s for s in ("11144477735", "Beatriz", EMAIL, "Rua Ficticia", "55290000") if s in texto]
    assert visivel["campos"]["valor_total"] == "20.00" and visivel["campos"]["chave_acesso"] == "1" * 44
    assert visivel["campos"]["emitente"]["nome"] == visivel["proveniencia"]["emitente.nome"]["valor_original"] == "Loja Ltda"
    assert originais.fiscal_visivel(visivel) == visivel
    assert originais.participante_visivel(visivel, "destinatario", NOME) == "⟦nome protegido⟧"

    fid = originais.inserir("documentos_fiscais", {
        "ws": ws, "envio_id": 1, "sha256": "ficticio-cofre", "modelo": "65", "tipo": "nfce", "criado_em": db.agora(),
    }, {"dados": json.dumps(dados)}, {"dados": json.dumps(visivel)})
    entrar(cliente, "operador")
    assert "Beatriz" not in cliente.get(f"/api/documentos-fiscais/{fid}").text
    url = f"/api/documentos-fiscais/{fid}/revelar"
    assert cliente.post(url, json={"motivo": "Conferir"}).status_code == 403
    entrar(cliente, "revisor")
    assert cliente.post(url, json={"motivo": ""}).status_code == 400
    assert cliente.post(url, json={"motivo": "Conferir"}).json()["campos"]["destinatario"]["nome"] == NOME


def test_dividir_reprocessar_e_excluir_usam_e_apagam_o_original(cliente, ws):
    entrar(cliente, "operador")
    with fitz.open() as d:
        for n in (1, 2):
            d.new_page().insert_text((50, 60), CONTRATO.replace("Pagina 1 de 1", f"Pagina {n} de 2"), fontsize=11)
        conteudo = d.tobytes()
    r = cliente.post(f"/api/ws/{ws}/envios", files=[("arquivos", ("duas.pdf", conteudo, "application/pdf"))])
    e = esperar(cliente, r.json()["id"])
    did = e["docs"][0]["id"]
    assert (e["docs"][0]["pag_ini"], e["docs"][0]["pag_fim"]) == (1, 2)
    entrar(cliente, "revisor")
    assert cliente.post(f"/api/docs/{did}/decisao", json={"acao": "reprocessar"}).status_code == 200
    assert cliente.post(f"/api/docs/{did}/decisao", json={"acao": "dividir", "pagina": 2}).status_code == 200
    novo = db.q("SELECT * FROM docs WHERE envio_id=? AND pag_ini=2", (e["envio"]["id"],), um=True)
    assert novo["cpf"] is None and originais.abrir("docs", novo)["cpf"] == CPF
    assert not [s for s in SEGREDOS if s in _tudo_do_banco()]
    pid = e["paginas"][1]["id"]
    assert cliente.delete(f"/api/docs/{novo['id']}").status_code == 200
    p = db.q("SELECT * FROM paginas WHERE id=?", (pid,), um=True)
    assert p["privado"] is None and p["texto"] is None and p["img"] is None


def test_falha_no_meio_nao_deixa_registro_pela_metade(ws, monkeypatch):
    def falhar(*a):
        raise cofre.ErroCofre("teste")
    antes = db.q("SELECT COUNT(*) c FROM docs", um=True)["c"]
    monkeypatch.setattr(cofre, "cifrar_texto", falhar)
    with pytest.raises(cofre.ErroCofre):
        originais.inserir("docs", {"ws": ws, "tipo": "Contrato"}, {"cpf": CPF})
    assert db.q("SELECT COUNT(*) c FROM docs", um=True)["c"] == antes


# ------------------------------------------------------------------ dados antigos e chave
def test_dados_antigos_aparecem_protegidos_e_a_migracao_criptografa(cliente, ws):
    if not db.POSTGRES:
        # As versões antigas não zeravam o que apagavam: o texto sobra nas páginas livres do arquivo do banco.
        db.q("PRAGMA secure_delete=OFF")
        sobra = db.x("INSERT INTO eventos(envio_id, texto) VALUES(0, ?)", (f"{EMAIL} " * 2000,))
        db.x("DELETE FROM eventos WHERE id=?", (sobra,))
        db.q("PRAGMA wal_checkpoint(TRUNCATE)")
        assert EMAIL.encode() in config.BANCO.read_bytes()
        db.q("PRAGMA secure_delete=ON")
    eid = db.x("INSERT INTO envios(ws, nome, status) VALUES(?, 'antigo', 'concluido')", (ws,))
    pid = db.x("""INSERT INTO paginas(envio_id, n, status, texto, linhas, pessoa, cpf, sensiveis, sinais)
                  VALUES(?,1,'feita',?,'[]',?,?,'[]',?)""",
               (eid, CONTRATO, NOME, CPF, json.dumps([f"Texto de {NOME}"])))
    did = db.x("""INSERT INTO docs(envio_id, ws, tipo, conf, pag_ini, pag_fim, pessoa, cpf, sensiveis, status, dados)
                  VALUES(?,?,'Outros',90,1,1,?,?,'[]','confirmado',?)""",
               (eid, ws, NOME, CPF, json.dumps({"campos": {"objeto": f"Contato: {EMAIL}"}})))
    db.x("INSERT INTO busca(doc_id, ws, texto) VALUES(?,?,?)", (did, ws, CONTRATO))
    nid = db.x("INSERT INTO notas(ws, numero, cnpj_prestador, xml, status) VALUES(?, '8801', '1', ?, 'pendente')",
               (ws, f"<a>{CPF}</a>"))
    antigo = config.PAGINAS / f"{eid}_0001.png"
    antigo.write_bytes(b"\x89PNG pagina antiga")
    entrar(cliente, "operador")
    assert not [s for s in SEGREDOS if s in cliente.get(f"/api/docs/{did}").text]

    falta = criptografar_dados.contar()
    assert falta["paginas"] >= 1 and falta["docs"] >= 1 and falta["notas"] >= 1 and falta["arquivos"] >= 1
    assert criptografar_dados.main([]) == 0 and criptografar_dados.main(["--aplicar"]) == 1
    assert criptografar_dados.contar() == falta and antigo.read_bytes().startswith(b"\x89PNG")  # só contou

    assert criptografar_dados.main(["--aplicar", "--copia-feita", "--sistema-parado"]) == 0
    assert set(criptografar_dados.contar().values()) == {0}
    assert cofre.cifrado(antigo.read_bytes()) and arquivos.ler(antigo) == b"\x89PNG pagina antiga"
    assert originais.abrir("paginas", db.q("SELECT * FROM paginas WHERE id=?", (pid,), um=True))["texto"] == CONTRATO
    assert CPF in originais.abrir("notas", db.q("SELECT * FROM notas WHERE id=?", (nid,), um=True))["xml"]
    assert not [s for s in SEGREDOS if s in _tudo_do_banco()]
    if not db.POSTGRES:
        for arq in config.DADOS.glob("concilia.db*"):  # nem nas sobras do arquivo do banco
            bruto = arq.read_bytes()
            assert not [s for s in SEGREDOS if s.encode() in bruto], arq.name
    # Rodar de novo não muda o que já está pronto.
    antes = db.q("SELECT privado FROM paginas WHERE id=?", (pid,), um=True)
    assert criptografar_dados.main(["--aplicar", "--copia-feita", "--sistema-parado"]) == 0
    assert db.q("SELECT privado FROM paginas WHERE id=?", (pid,), um=True) == antes


def test_migracao_avisa_quando_o_storage_nao_aceita(cliente, monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "https://exemplo.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_CHAVE", "sb_secret_teste")
    monkeypatch.setattr(arquivos, "_requisicao", lambda *a, **k: (_ for _ in ()).throw(ConnectionError()))
    assert criptografar_dados.main(["--aplicar", "--copia-feita", "--sistema-parado"]) == 1


def test_preparar_chave_cria_uma_vez_e_nunca_troca(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text(f"OUTRA=valor\n{cofre.VARIAVEL}=\n", encoding="utf-8")
    monkeypatch.setattr(config, "BANCO_URL", "")
    monkeypatch.setattr(config, "BANCO", tmp_path / "novo.db")
    antes = env.read_text(encoding="utf-8")
    assert preparar_chave.preparar(env=env) is None  # já há uma chave válida no ambiente: não faz nada
    assert env.read_text(encoding="utf-8") == antes

    monkeypatch.setenv(cofre.VARIAVEL, " ")
    assert preparar_chave.preparar(env=env) is None
    linhas = [ln for ln in env.read_text(encoding="utf-8").splitlines() if ln.startswith(cofre.VARIAVEL)]
    assert len(linhas) == 1 and "OUTRA=valor" in env.read_text(encoding="utf-8")
    valor = linhas[0].split("=", 1)[1]
    cofre._abrir_chave(valor)
    assert valor not in capsys.readouterr().out
    monkeypatch.setenv(cofre.VARIAVEL, "curta")
    assert preparar_chave.preparar(env=env) and valor in env.read_text(encoding="utf-8")


def test_preparar_chave_recusa_banco_compartilhado_ou_ja_usado(tmp_path, monkeypatch):
    import sqlite3
    env = tmp_path / ".env"
    monkeypatch.setenv(cofre.VARIAVEL, " ")
    monkeypatch.setattr(config, "BANCO_URL", "postgresql://exemplo")
    assert "compartilhado" in preparar_chave.preparar(env=env) and not env.exists()
    monkeypatch.setattr(config, "BANCO_URL", "")
    banco = tmp_path / "usado.db"
    con = sqlite3.connect(banco)
    con.executescript("CREATE TABLE cofre(id TEXT, valor TEXT); INSERT INTO cofre VALUES('conferencia', 'x');")
    con.close()
    monkeypatch.setattr(config, "BANCO", banco)
    assert "Recupere a chave" in preparar_chave.preparar(env=env) and not env.exists()


def test_exemplos_aprendidos_nao_guardam_nomes(doc, ws):
    pipeline.aprender(ws, "Outros", doc["id"])
    palavras = json.loads(db.q("SELECT palavras FROM exemplos WHERE ws=? ORDER BY id DESC", (ws,), um=True)["palavras"])
    assert "limpeza" in palavras and not {"beatriz", "ficticia", "moura", "protegido"} & set(palavras)
