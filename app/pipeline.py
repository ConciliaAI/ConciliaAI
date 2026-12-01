"""Fila de envios: processa página por página, salva cada uma (ponto de retomada) e agrupa em documentos."""
import hashlib
import io
import json
import re
import threading
import time
import zipfile
from pathlib import Path

from . import analise, conciliacao, config, danfe, db, fiscal, ocr, originais, protecao_ia, roteador_fiscal
from .classificacao_subtipos import identificar_subtipo, TIPO_COMPATIVEL
from . import arquivos as armazenamento
from .config import ENVIOS, PAGINAS

EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")


def importar_xml(eid: int, ws: str, caminho: Path, nome: str) -> bool:
    """Despacha XML fiscal pela família e persiste o resultado sem OCR.

    NFS-e continua na tabela notas e no parser fiscal legado.
    NF-e, NFC-e e CT-e ficam em documentos_fiscais, sem contaminação da conciliação de serviços.
    """
    conteudo = armazenamento.ler(caminho)
    try:
        fiscal_dados = roteador_fiscal.interpretar(conteudo)
        if fiscal_dados is None:
            nota = fiscal.ler_nfse_xml(conteudo)
            _, nova = conciliacao.salvar_nota(
                ws, nota, "xml", eid, xml=conteudo.decode("utf-8", "replace"))
            if not nova:
                db.evento(eid, f"Nota NFS-e {nota['numero']} ({nome}) já cadastrada: dados atualizados.")
            return True
        campos = fiscal_dados["campos"]
        import hashlib
        sha = hashlib.sha256(conteudo).hexdigest()
        tipo = fiscal_dados["tipo"]
        versao = fiscal_dados["versao"]
        emissor = (campos.get("emitente") or {}).get("nome")
        destinatario = (campos.get("destinatario") or {}).get("nome")
        visivel = originais.fiscal_visivel(fiscal_dados)
        novo = originais.inserir("documentos_fiscais", {
            "ws": ws, "envio_id": eid, "nome_arquivo": nome, "caminho_xml": str(caminho), "sha256": sha,
            "modelo": fiscal_dados["modelo"], "tipo": tipo, "versao": versao, "numero": campos.get("numero"),
            "chave": campos.get("chave_acesso"), "emissao": campos.get("emissao"),
            "emissor": originais.participante_visivel(visivel, "emitente", emissor),
            "destinatario": originais.participante_visivel(visivel, "destinatario", destinatario),
            "criado_em": db.agora(),
        }, {"dados": json.dumps(fiscal_dados, ensure_ascii=False)},
            {"dados": json.dumps(visivel, ensure_ascii=False)}, ignorar=True)
        if not novo:
            original = db.q("SELECT id, envio_id FROM documentos_fiscais WHERE ws=? AND sha256=?",
                            (ws, sha), um=True)
            db.evento(eid, f"XML já cadastrado: {nome} (registro fiscal #{original['id'] if original else '?'})")
            return False
        db.evento(eid, f"XML {tipo.upper()} modelo {fiscal_dados['modelo']} interpretado: {nome}"
                       + (f" ({len(fiscal_dados['avisos'])} advertência(s))"
                          if fiscal_dados["avisos"] else ""))
        return True
    except ValueError as erro:
        db.evento(eid, f"XML ignorado: {nome} ({erro})")
        return False


# ------------------------------------------------------------------ envio novo
MAX_PAGINAS = config.MAX_PAGINAS  # por arquivo (CONCILIA_MAX_PAGINAS no .env)
MAX_BYTES = config.MAX_MB * 1024 * 1024  # por arquivo, também para cada arquivo de dentro de um ZIP
MAX_ZIP_TOTAL = 4 * MAX_BYTES  # soma do que sai de um ZIP (protege contra "zip bomb")


def _abrir_zip(caminho: Path, pasta: Path, i: int) -> list[Path]:
    """Extrai os arquivos aceitos de um ZIP, lendo com limite de tamanho (o tamanho declarado no ZIP pode mentir)."""
    saida, total = [], 0
    with zipfile.ZipFile(io.BytesIO(armazenamento.ler(caminho))) as z:
        for j, info in enumerate(sorted(z.infolist(), key=lambda k: k.filename)):
            if info.is_dir() or not info.filename.lower().endswith(EXTS + (".xml",)):
                continue
            with z.open(info) as f:
                conteudo = f.read(MAX_BYTES + 1)
            if len(conteudo) > MAX_BYTES:
                raise ValueError(f"“{Path(info.filename).name}” passa de {config.MAX_MB} MB descompactado")
            total += len(conteudo)
            if total > MAX_ZIP_TOTAL:
                raise ValueError(f"o conteúdo descompactado passa de {MAX_ZIP_TOTAL // (1024 * 1024)} MB")
            nome_z = "".join(c if c.isalnum() or c in "._-" else "_" for c in Path(info.filename).name)
            destino = pasta / f"{i:03d}_{j:03d}_{nome_z}"
            armazenamento.gravar(destino, conteudo)
            saida.append(destino)
    return saida


def criar_envio(ws: str, arquivos: list[tuple[str, bytes]], origem: str, usuario: str | None = None,
                permitir_repetido: bool = False, retornar_detalhes: bool = False,
                ao_criar_envio=None) -> int | dict:
    nome = arquivos[0][0] if len(arquivos) == 1 else f"{len(arquivos)} arquivos"

    def criar_registro(conn):
        cur = conn.execute(
            "INSERT INTO envios(ws, nome, origem, criado_em, status, usuario, servidor) VALUES(?,?,?,?, 'recebendo', ?, ?)",
            (ws, nome, origem, db.agora(), usuario, config.SERVIDOR_ID),
        )
        envio_id = cur.lastrowid
        # O vínculo com a chave idempotente é confirmado na mesma transação do envio.
        if ao_criar_envio is not None:
            ao_criar_envio(conn, envio_id)
        return envio_id

    eid = db.transacao(criar_registro)
    pasta = ENVIOS / str(eid)
    pasta.mkdir(parents=True, exist_ok=True)
    salvos, xmls = [], []
    arquivos_duplicados = 0
    for i, (nome_arq, conteudo) in enumerate(arquivos):
        digest = hashlib.sha256(conteudo).hexdigest()

        def _registrar_arquivo(_conn):
            if db.POSTGRES:
                db.q("SELECT pg_advisory_xact_lock(hashtext(?))", (f"arq:{ws}:{digest}",))
            anterior = db.q("SELECT envio_id FROM arquivos WHERE ws=? AND sha256=?", (ws, digest), um=True)
            if anterior and not permitir_repetido:
                return anterior["envio_id"]
            db.x("INSERT INTO arquivos(ws, sha256, envio_id, nome) VALUES(?,?,?,?)", (ws, digest, eid, nome_arq))
            return None

        duplicado_eid = db.transacao(_registrar_arquivo)
        if duplicado_eid is not None:
            arquivos_duplicados += 1
            db.evento(eid, f"“{nome_arq}” já foi enviado no envio #{duplicado_eid}. Ignorado para não duplicar.")
            continue
        seguro = f"{i:03d}_" + "".join(c if c.isalnum() or c in "._-" else "_" for c in Path(nome_arq).name)
        caminho = pasta / seguro
        armazenamento.gravar(caminho, conteudo)
        armazenamento.enviar(caminho)  # cópia do original no Storage (quando configurado)
        if seguro.lower().endswith(".zip"):
            try:
                extraidos = _abrir_zip(caminho, pasta, i)
            except (zipfile.BadZipFile, ValueError, OSError) as erro:
                # Sem isso o envio ficava preso em "recebendo" e o mesmo arquivo não podia ser reenviado.
                db.x("DELETE FROM arquivos WHERE envio_id=? AND sha256=?", (eid, digest))
                db.evento(eid, f"ZIP ignorado: {nome_arq} ({erro if isinstance(erro, ValueError) else 'arquivo corrompido ou não é ZIP'})")
                continue
            for destino in extraidos:
                (xmls if destino.name.lower().endswith(".xml") else salvos).append(destino)
        elif seguro.lower().endswith(".xml"):
            xmls.append(caminho)
        elif seguro.lower().endswith(EXTS):
            salvos.append(caminho)
    n_xml = sum(importar_xml(eid, ws, x, x.name[4:]) for x in xmls)
    if n_xml:
        db.x("UPDATE envios SET notas_xml=? WHERE id=?", (n_xml, eid))
        db.evento(eid, f"{n_xml} documento(s) fiscal(is) lido(s) diretamente do XML, sem OCR.")
    n = 0
    arquivos_com_paginas = 0
    for arq in salvos:
        try:
            paginas = ocr.contar_paginas(str(arq), armazenamento.ler(arq))
        except ValueError as erro:
            db.evento(eid, f"Arquivo ignorado: {arq.name[4:]} ({erro})")
            continue
        except Exception:
            db.evento(eid, f"Arquivo ignorado (não abriu): {arq.name[4:]}")
            continue
        if len(paginas) > MAX_PAGINAS:
            db.evento(eid, f"Arquivo ignorado: {arq.name[4:]} tem {len(paginas)} páginas (limite de {MAX_PAGINAS} por arquivo).")
            continue
        if paginas:
            arquivos_com_paginas += 1
        for idx, origem_t in paginas:
            n += 1
            db.x("INSERT INTO paginas(envio_id, n, arquivo, indice, origem_tipo) VALUES(?,?,?,?,?)",
                 (eid, n, str(arq), idx, origem_t))
    if n == 0 and n_xml:
        db.x("UPDATE envios SET status='concluido', terminado_em=? WHERE id=?", (db.agora(), eid))
        conciliacao.conciliar(ws)
    elif n == 0:
        ultimo = db.q("SELECT texto FROM eventos WHERE envio_id=? ORDER BY id DESC LIMIT 1", (eid,), um=True)
        db.x("UPDATE envios SET status='recusado', erro=? WHERE id=?",
             (ultimo["texto"] if ultimo else "Nenhum arquivo legível (use XML da NFS-e, PDF, imagem ou ZIP).", eid))
    else:
        db.x("UPDATE envios SET status='fila', total=? WHERE id=?", (n, eid))
        db.evento(eid, f"Recebido: {n} páginas em {len(salvos)} arquivo(s)")
        if n_xml:
            # Os contratos deste envio ainda vão ser lidos: as notas ficam "Aguardando" e são conferidas
            # no fim do envio, para não aparecer "sem contrato" por alguns minutos.
            db.evento(eid, "As notas serão conferidas quando as páginas deste envio terminarem de ser lidas.")
    if not retornar_detalhes:
        return eid

    documentos_aceitos = n_xml + arquivos_com_paginas
    return {
        "envio_id": eid,
        "status": "concluido" if n == 0 and n_xml else ("fila" if n else "recusado"),
        "documentos_aceitos": documentos_aceitos,
        "documentos_xml": n_xml,
        "arquivos_com_paginas": arquivos_com_paginas,
        "paginas_enfileiradas": n,
        "arquivos_duplicados": arquivos_duplicados,
        "somente_duplicados": documentos_aceitos == 0 and arquivos_duplicados == len(arquivos),
    }


# ---------------------------------------------------------------- processamento
class FalhaSimulada(Exception):
    pass


TENTATIVAS = 3  # falhas seguidas na mesma página antes de pulá-la


class Trabalhador(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.acordar = threading.Event()
        self.parar = threading.Event()
        self.tentativas = {}  # (envio, página) -> falhas seguidas ao ler a página

    def encerrar(self, timeout: float = 5.0) -> None:
        self.parar.set()
        self.acordar.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout=timeout)

    def _reservar_proximo_envio(self) -> dict | None:
        def _claim(_conn):
            sql = """SELECT * FROM envios WHERE status='fila' AND (servidor=? OR servidor IS NULL)
                     ORDER BY id LIMIT 1"""
            if db.POSTGRES:
                sql += " FOR UPDATE SKIP LOCKED"
            e = db.q(sql, (config.SERVIDOR_ID,), um=True)
            if not e:
                return None
            if db.alterar(
                "UPDATE envios SET status='processando', erro=NULL WHERE id=? AND status='fila'",
                (e["id"],),
            ) != 1:
                return None
            e["status"] = "processando"
            return e

        return db.transacao(_claim)

    def run(self):
        try:
            ocr.aquecer()
        except Exception:
            pass  # sem o aquecimento, o modelo carrega na primeira página
        # Envios que estavam no meio quando o programa fechou: retomar de onde pararam. Só os recebidos
        # neste computador: com o banco compartilhado, os dos outros continuam com quem os recebeu.
        for e in db.q("SELECT * FROM envios WHERE status='processando' AND (servidor=? OR servidor IS NULL)",
                      (config.SERVIDOR_ID,)):
            if db.alterar("UPDATE envios SET status='fila', retomadas=retomadas+1 WHERE id=? AND status='processando'", (e["id"],)) == 1:
                db.evento(e["id"], f"O programa foi fechado no meio. Retomando da página {e['feitas'] + 1}, sem repetir as anteriores.")
        while not self.parar.is_set():
            e = self._reservar_proximo_envio()
            if not e:
                self.acordar.wait(1.5)
                self.acordar.clear()
                continue
            try:
                self.processar(e)
            except FalhaSimulada as erro:
                self.falhou(e["id"], str(erro), automatico=True)
            except Exception as erro:  # qualquer falha real
                self.falhou(e["id"], f"{type(erro).__name__}: {erro}", automatico=True)

    def falhou(self, eid, msg, automatico):
        e = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
        if not e or e["status"] == "cancelado":
            return
        if db.alterar("UPDATE envios SET status='falhou', erro=? WHERE id=? AND status IN ('fila','processando')", (msg, eid)) != 1:
            return
        db.evento(eid, f"Falha na página {e['feitas'] + 1}: {msg}. As {e['feitas']} páginas anteriores estão salvas.")
        if automatico and not self.parar.is_set():
            def retomar():
                if self.parar.wait(4):
                    return
                atual = db.q("SELECT status FROM envios WHERE id=?", (eid,), um=True)
                if atual and atual["status"] == "falhou":
                    retomar_envio(eid, "Retomada automática")
                    self.acordar.set()
            threading.Thread(target=retomar, daemon=True).start()

    def processar(self, e):
        eid, ws = e["id"], e["ws"]
        cfg = db.get_config(ws)
        usar_claude = cfg.get("usar_claude") == "1"
        motor = "ia" if usar_claude and analise.config.ia_configurada() else "local"
        if db.alterar(
            "UPDATE envios SET status='processando', erro=NULL, motor=? WHERE id=? AND status IN ('fila','processando')",
            (motor, eid),
        ) != 1:
            return
        tipos = db.tipos_ws(ws)
        exemplos = db.q("SELECT * FROM exemplos WHERE ws=?", (ws,))
        pendentes = db.q("SELECT * FROM paginas WHERE envio_id=? AND status='pendente' ORDER BY n", (eid,))
        aberto, conteudo = None, None  # último arquivo decifrado (só na memória), para não decifrar a cada página
        for p in pendentes:
            if self.parar.is_set():
                return
            estado = db.q("SELECT status, falha_simulada FROM envios WHERE id=?", (eid,), um=True)
            if not estado or estado["status"] == "cancelado":
                return  # o evento já foi registrado por quem cancelou
            if estado["status"] == "pausado":
                db.evento(eid, f"Pausado na página {p['n']}.")
                return
            if estado["falha_simulada"]:
                db.x("UPDATE envios SET falha_simulada=0 WHERE id=?", (eid,))
                raise FalhaSimulada("queda simulada de conexão")
            anterior = originais.pagina_anterior(eid, p["n"])
            png, imagem = PAGINAS / f"{eid}_{p['n']:04d}.png", io.BytesIO()
            try:
                if aberto != p["arquivo"]:
                    aberto, conteudo = None, armazenamento.ler(p["arquivo"])
                    if conteudo is None:
                        raise FileNotFoundError("o arquivo enviado não está neste computador")
                    aberto = p["arquivo"]
                larg, alt, texto, linhas, fonte = ocr.renderizar(p["arquivo"], p["indice"], p["origem_tipo"], imagem, conteudo)
                r = analise.analisar(imagem, texto, tipos, anterior, exemplos, usar_claude, linhas, str(eid),
                                     protecao_ia.conhecidos_do_envio(eid) if usar_claude else ())
            except Exception as erro:
                # Falha passageira (ex.: rede): sobe, e a retomada automática tenta de novo. Se a mesma página
                # falhar TENTATIVAS vezes, ela é pulada; antes o envio ficava em falhou → fila para sempre.
                chave = (eid, p["n"])
                self.tentativas[chave] = self.tentativas.get(chave, 0) + 1
                if self.tentativas[chave] < TENTATIVAS:
                    raise
                del self.tentativas[chave]
                motivo = f"{type(erro).__name__}: {erro}"[:300]
                db.x("UPDATE paginas SET status='erro', sinais=? WHERE id=?",
                     (json.dumps([f"Não foi possível ler esta página ({motivo})"], ensure_ascii=False), p["id"]))
                db.x("UPDATE envios SET feitas=(SELECT COUNT(*) FROM paginas WHERE envio_id=? AND status IN ('feita','erro')) WHERE id=?",
                     (eid, eid))
                db.evento(eid, f"Página {p['n']} pulada depois de {TENTATIVAS} tentativas ({motivo}). As demais continuam.")
                continue
            armazenamento.gravar(png, imagem.getvalue())
            original = {"texto": texto, "linhas": json.dumps(linhas, ensure_ascii=False), "pessoa": r["pessoa"],
                        "cpf": r["cpf"], "sensiveis": json.dumps(r["sensiveis"], ensure_ascii=False)}
            conhecidos = originais.extras(original)
            originais.atualizar("paginas", p["id"], original, {
                "status": "feita", "img": armazenamento.chave(png), "largura": larg, "altura": alt,
                "texto": originais.mascarar(texto, conhecidos), "fonte_texto": fonte, "tipo": r["tipo"],
                "conf": r["conf"], "inicio": int(r["inicio"]),
                "sinais": originais.mascarar_lista(json.dumps(r["sinais"], ensure_ascii=False), conhecidos),
                "candidatos": json.dumps(r["candidatos"], ensure_ascii=False),
                "empresa": originais.mascarar_empresa(r["empresa"]), "motor": r["motor"]})
            armazenamento.enviar(png)  # cópia da página no Storage, em segundo plano
            db.x("UPDATE envios SET feitas=(SELECT COUNT(*) FROM paginas WHERE envio_id=? AND status IN ('feita','erro')) WHERE id=?",
                 (eid, eid))
        if self.parar.is_set():
            return
        estado_pos = db.q("SELECT status FROM envios WHERE id=?", (eid,), um=True)
        if not estado_pos or estado_pos["status"] != "processando":
            return
        agrupar(eid)
        conciliacao.extrair_envio(eid)
        # DANFE (NF-e de produto) não tem contrato: a conferência é da nota com ela mesma (app/danfe.py).
        r_danfe = danfe.registrar_envio(eid)
        if r_danfe["notas"]:
            db.evento(eid, f"DANFE: {r_danfe['notas']} nota(s) conferida(s), {r_danfe['com_problema']} com problema "
                           "(enviadas para a Revisão humana).")
        r = conciliacao.conciliar(ws)
        if db.alterar(
            "UPDATE envios SET status='concluido', terminado_em=? WHERE id=? AND status='processando'",
            (db.agora(), eid),
        ) != 1:
            return
        n_docs = db.q("SELECT COUNT(*) c FROM docs WHERE envio_id=?", (eid,), um=True)["c"]
        n_rev = db.q("SELECT COUNT(*) c FROM docs WHERE envio_id=? AND status='revisao'", (eid,), um=True)["c"]
        db.evento(eid, f"Concluído: {n_docs} documentos separados, {n_rev} para confirmar. "
                       f"Conciliação: {r['com_divergencia']} de {r['notas']} nota(s) com divergência.")


def retomar_envio(eid, motivo="Retomado"):
    def _retomar(_conn):
        e = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
        if not e or e["status"] not in ("falhou", "pausado"):
            return False
        if db.alterar(
            "UPDATE envios SET status='fila', retomadas=retomadas+1 WHERE id=? AND status IN ('falhou','pausado')",
            (eid,),
        ) != 1:
            return False
        db.evento(eid, f"{motivo}: continua da página {e['feitas'] + 1} (as anteriores já estavam salvas).")
        return True

    return db.transacao(_retomar)


# ------------------------------------------------------------------ agrupamento
def _chave_texto(texto: str) -> str:
    return "".join(ch for ch in analise.norm(texto or "") if ch.isalnum())


def integridade(pags: list[dict], todas: list[dict] | None = None) -> list[str]:
    """Problemas do documento pela numeração ("3 de 9") e pelo texto: página repetida, páginas faltando,
    página escaneada duas vezes. Lista vazia = documento inteiro."""
    problemas = []
    nums = [(p, analise.extrair_basico(p["texto"] or "")["pag"]) for p in pags]
    com_num = [(p, k) for p, k in nums if k]
    if com_num:
        totais = [k[1] for _, k in com_num]
        n = max(set(totais), key=totais.count)
        vistos = {}
        for p, (k, tot) in com_num:
            if tot == n and 1 <= k <= n:
                vistos.setdefault(k, []).append(p["n"])
        for k, onde in sorted(vistos.items()):
            if len(onde) > 1:
                problemas.append(f"Página repetida: a página {k} de {n} aparece {len(onde)} vezes (págs. {', '.join(map(str, onde))} do lote)")
        faltam = [k for k in range(1, n + 1) if k not in vistos]
        sem_num = len(pags) - len(com_num)  # páginas ilegíveis podem ser justamente as que "faltam"
        if faltam and len(faltam) > sem_num and len(com_num) >= max(2, len(pags) // 2):
            lista = ", ".join(map(str, faltam[:6])) + ("…" if len(faltam) > 6 else "")
            problemas.append(f"Documento incompleto: falta{'m' if len(faltam) > 1 else ''} a{'s' if len(faltam) > 1 else ''} página{'s' if len(faltam) > 1 else ''} {lista} de {n}")
    # Mesma folha escaneada duas vezes (texto praticamente igual, sem depender da numeração).
    chaves = {}
    for p in (todas or pags):
        c = _chave_texto(p["texto"])
        if len(c) >= 200:
            chaves.setdefault(c, []).append(p["n"])
    meus = {p["n"] for p in pags}
    for onde in chaves.values():
        if len(onde) > 1 and meus & set(onde[1:]):
            texto = f"Página escaneada duas vezes: o conteúdo das págs. {', '.join(map(str, onde))} do lote é igual"
            if not any(texto[:40] in x or "Página repetida" in x for x in problemas):
                problemas.append(texto)
    return problemas


def atualizar_subtipo(did: int, forcar: bool = False) -> dict | None:
    """Calcula o subtipo para o documento inteiro; preserva correção humana."""
    doc = db.q("SELECT envio_id, pag_ini, pag_fim, tipo, subtipo_manual FROM docs WHERE id=?",
               (did,), um=True)
    if not doc:
        return None
    if doc["subtipo_manual"] and not forcar:
        return None
    paginas = [p for p in originais.paginas(doc["envio_id"], doc["pag_ini"], doc["pag_fim"])
               if p["status"] == "feita"]
    texto = "\n".join(p["texto"] or "" for p in paginas)
    resultado = identificar_subtipo(texto)
    # Divergência entre a classificação existente e o subtipo exige revisão,
    # mas não interrompe a conciliação atual.
    esperado = TIPO_COMPATIVEL.get(resultado["subtipo"])
    if esperado and doc["tipo"] not in (esperado, "Não identificado"):
        resultado["revisao_necessaria"] = True
        resultado["evidencias"].append("Divergência em relação ao tipo principal: " + doc["tipo"])
    db.x("""UPDATE docs SET subtipo=?, subtipo_pontos=?, subtipo_evidencias=?,
           subtipo_alternativas=?, subtipo_revisao=?, subtipo_manual=0 WHERE id=?""",
         (resultado["subtipo"], resultado["pontuacao"],
          json.dumps(resultado["evidencias"], ensure_ascii=False),
          json.dumps(resultado["alternativas"], ensure_ascii=False),
          int(resultado["revisao_necessaria"]), did))
    return resultado


def indexar(did, ws, eid, ini, fim):
    """Refaz a busca do documento só com a cópia protegida: não dá para achar um documento pelo CPF."""
    texto = originais.texto_visivel(eid, ini, fim)
    db.x("DELETE FROM busca WHERE doc_id=?", (did,))
    db.x("INSERT INTO busca(doc_id, ws, texto) VALUES(?,?,?)", (did, ws, texto))


def _doc_de_paginas(eid, ws, pags, limiar, todas=None):
    tipo = pags[0]["tipo"]
    confs = [p["conf"] for p in pags]
    conf = min(confs)
    fraca = pags[confs.index(conf)]
    tipos_dif = {p["tipo"] for p in pags}
    duvida = "tipo"
    if len(pags) > 1 and (fraca is not pags[0] or len(tipos_dif) > 1):
        duvida = "fronteira"
    if tipo == "Não identificado":
        duvida = "tipo"
    status = "revisao" if conf < limiar or tipo == "Não identificado" else "confirmado"
    problemas = integridade(pags, todas)
    sinais_fraca = fraca["sinais"]
    motivo = f"página {fraca['n']}"
    if problemas:
        # Documento com página repetida ou faltando: uma pessoa decide antes de entrar na conferência.
        conf, status, duvida = min(conf, 55), "revisao", "integridade"
        sinais_fraca = json.dumps(problemas + json.loads(fraca["sinais"] or "[]"), ensure_ascii=False)
        motivo = problemas[0]
    def primeiro(campo):
        return next((p[campo] for p in pags if p[campo]), None)
    sens = []
    for p in pags:
        sens += json.loads(p["sensiveis"] or "[]")
    did = originais.inserir("docs", {
        "envio_id": eid, "ws": ws, "tipo": tipo, "conf": conf, "pag_ini": pags[0]["n"], "pag_fim": pags[-1]["n"],
        "empresa": primeiro("empresa"), "status": status, "duvida": duvida, "motivo": motivo, "sinais": sinais_fraca,
        "candidatos": pags[0]["candidatos"], "criado_em": db.agora(),
    }, {"pessoa": primeiro("pessoa"), "cpf": primeiro("cpf"), "sensiveis": json.dumps(sens, ensure_ascii=False)})
    db.x("UPDATE paginas SET doc_id=? WHERE envio_id=? AND n BETWEEN ? AND ?", (did, eid, pags[0]["n"], pags[-1]["n"]))
    indexar(did, ws, eid, pags[0]["n"], pags[-1]["n"])
    atualizar_subtipo(did)
    return did


def agrupar(eid):
    e = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
    limiar = int(db.get_config(e["ws"])["limiar"])
    for d in db.q("SELECT id FROM docs WHERE envio_id=?", (eid,)):
        db.x("DELETE FROM busca WHERE doc_id=?", (d["id"],))
    db.x("DELETE FROM docs WHERE envio_id=?", (eid,))
    pags = [p for p in originais.paginas(eid) if p["status"] == "feita"]
    grupo = []
    for p in pags:
        if grupo and p["inicio"]:
            _doc_de_paginas(eid, e["ws"], grupo, limiar, pags)
            grupo = []
        grupo.append(p)
    if grupo:
        _doc_de_paginas(eid, e["ws"], grupo, limiar, pags)


def reindexar_doc(did):
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    indexar(did, d["ws"], d["envio_id"], d["pag_ini"], d["pag_fim"])
    db.x("UPDATE paginas SET doc_id=? WHERE envio_id=? AND n BETWEEN ? AND ?", (did, d["envio_id"], d["pag_ini"], d["pag_fim"]))
    atualizar_subtipo(did, forcar=True)


def aprender(ws, tipo, did):
    """Guarda as palavras do documento confirmado como exemplo do tipo (ajuda os próximos).
    As palavras saem da cópia protegida, sem as etiquetas."""
    d = db.q("SELECT * FROM docs WHERE id=?", (did,), um=True)
    texto = originais.texto_visivel(d["envio_id"], d["pag_ini"], d["pag_ini"])
    pal = sorted(analise.palavras(re.sub(r"⟦[^⟧]*⟧", " ", texto)))
    if len(pal) >= 8:
        db.x("INSERT INTO exemplos(ws, tipo, palavras) VALUES(?,?,?)", (ws, tipo, json.dumps(pal[:400])))
