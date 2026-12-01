"""Testes determinísticos de concorrência, atomicidade e desbloqueio (ARQ. 06)."""
import io
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import arquivos, auth, conciliacao, config, db, fiscal, ocr, originais, pipeline, seed
from app.core.errors import DomainValidationError, RateLimitError
from app.main import app
from app.services import auth_service, conciliacao_service, ingestao_service, runtime


def _png_simples() -> bytes:
    im = Image.new("RGB", (200, 100), "white")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_arquivos_gravar_ler_e_miniaturas_concorrentes(tmp_path):
    alvo = tmp_path / "concorrente.bin"
    payload = b"conteudo-sigiloso-" * 500
    barreira = threading.Barrier(8)

    def _trabalhar(i: int):
        barreira.wait(timeout=5)
        if i % 2 == 0:
            arquivos.gravar(alvo, payload)
        else:
            lido = arquivos.ler(alvo)
            if lido is not None:
                assert lido == payload

    arquivos.gravar(alvo, payload)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_trabalhar, range(8)))
    assert arquivos.ler(alvo) == payload

    # Miniaturas concorrentes na API sem colisão de arquivo temporário
    seed.semear()
    cid = seed.criar_conta(f"Conc Mini {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cliente Mini", conta_id=cid)
    login = f"adm_mini_{secrets.token_hex(4)}"
    auth.criar_usuario(cid, login, "Admin Mini", "senha-segura-1", "admin")
    eid = db.x("INSERT INTO envios(ws, nome, status, total) VALUES(?,'m.pdf','concluido',1)", (ws,))
    png_path = config.PAGINAS / f"{eid}_0001.png"
    arquivos.gravar(png_path, _png_simples())
    pid = originais.inserir(
        "paginas",
        {"envio_id": eid, "n": 1, "status": "feita", "img": arquivos.chave(png_path)},
        {"texto": "Contrato Teste", "linhas": "[]"},
        {"texto": "Contrato Teste"},
    )

    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": login, "senha": "senha-segura-1"}).status_code == 200
        cookies = dict(c.cookies)
        bar = threading.Barrier(6)

        def _buscar_mini(_i):
            bar.wait(timeout=5)
            with TestClient(app, cookies=cookies) as cl:
                return cl.get(f"/api/paginas/{pid}/imagem?largura=180")

        with ThreadPoolExecutor(max_workers=6) as pool:
            respostas = list(pool.map(_buscar_mini, range(6)))
        assert all(r.status_code == 200 and r.content[:2] == b"\xff\xd8" for r in respostas)


def test_rate_limit_login_thread_safe():
    login = f"rl_{secrets.token_hex(4)}"
    cid = seed.criar_conta(f"Emp RL {secrets.token_hex(4)}")
    auth.criar_usuario(cid, login, "User RL", "senha-segura-1", "operador")
    barreira = threading.Barrier(8)

    def _tentar(_i):
        barreira.wait(timeout=5)
        try:
            auth.entrar(login, "errada")
        except Exception as exc:
            return type(exc)
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        tipos = list(pool.map(_tentar, range(8)))
    assert all(t is not None for t in tipos)
    with pytest.raises(RateLimitError):
        auth.entrar(login, "errada")
    auth._erros_login.pop(login, None)


def test_cadastro_concorrente_fornecedor_sem_erro_500():
    seed.semear()
    cid = seed.criar_conta(f"Emp Forn {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cli Forn", conta_id=cid)
    cnpj = "87.000.001/1001-78"
    bar1 = threading.Barrier(8)

    def _upsert(_i):
        bar1.wait(timeout=5)
        return conciliacao.fornecedor(ws, cnpj, "Limpeza Brilho ME")

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(_upsert, range(8)))
    assert len(set(ids)) == 1
    assert db.q("SELECT COUNT(*) c FROM fornecedores WHERE ws=?", (ws,), um=True)["c"] == 1

    cnpj2 = "11.222.333/0001-81"
    bar2 = threading.Barrier(6)

    def _cad(i):
        bar2.wait(timeout=5)
        return conciliacao_service.cadastrar_fornecedor(
            ws,
            {"cnpj": cnpj2, "nome": f"Fornecedor {i}"},
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        res = list(pool.map(_cad, range(6)))
    assert all(r["ok"] for r in res)
    assert db.q("SELECT COUNT(*) c FROM fornecedores WHERE ws=? AND cnpj=?", (ws, fiscal.so_digitos(cnpj2)), um=True)["c"] == 1


def test_criacao_concorrente_de_conta_mesmo_usuario():
    login = f"dup_{secrets.token_hex(4)}"
    prefixo = f"EmpDup-{secrets.token_hex(4)}"
    barreira = threading.Barrier(6)

    def _criar(i):
        barreira.wait(timeout=5)
        try:
            auth_service.criar_conta(
                {
                    "empresa": f"{prefixo}-{i}",
                    "nome": "Pessoa Teste",
                    "usuario": login,
                    "senha": "senha-forte-1",
                }
            )
            return "ok"
        except DomainValidationError:
            return "duplicado"

    with ThreadPoolExecutor(max_workers=6) as pool:
        resultados = list(pool.map(_criar, range(6)))
    assert resultados.count("ok") == 1
    assert resultados.count("duplicado") == 5
    contas = db.q("SELECT COUNT(*) c FROM contas WHERE nome LIKE ?", (f"{prefixo}-%",), um=True)["c"]
    assert contas == 1


def test_cancelamento_concorrente_nao_sobrescreve_para_concluido(monkeypatch):
    seed.semear()
    cid = seed.criar_conta(f"Emp Canc {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cli Canc", conta_id=cid)
    d = fitz.open()
    d.new_page().insert_text((60, 80), "CONTRATO DE PRESTACAO DE SERVICOS", fontsize=14)
    eid = pipeline.criar_envio(ws, [("doc.pdf", d.tobytes())], "Teste CAS")

    iniciou = threading.Event()
    liberar = threading.Event()
    original_renderizar = ocr.renderizar

    def _render_lento(*args, **kwargs):
        iniciou.set()
        liberar.wait(timeout=5)
        return original_renderizar(*args, **kwargs)

    monkeypatch.setattr(ocr, "renderizar", _render_lento)
    worker = pipeline.Trabalhador()
    envio = db.q("SELECT * FROM envios WHERE id=?", (eid,), um=True)
    t = threading.Thread(target=worker.processar, args=(envio,))
    t.start()
    assert iniciou.wait(timeout=5)
    ingestao_service.cancelar_envio(eid, "Revisor CAS")
    liberar.set()
    t.join(timeout=5)
    assert db.q("SELECT status FROM envios WHERE id=?", (eid,), um=True)["status"] == "cancelado"

    # Também testa CAS imediato antes da gravação final de concluído
    eid2 = pipeline.criar_envio(ws, [("doc2.pdf", d.tobytes())], "Teste CAS 2", permitir_repetido=True)
    monkeypatch.setattr(ocr, "renderizar", original_renderizar)
    orig_conciliar = conciliacao.conciliar

    def _conciliar_e_cancelar(target_ws):
        res = orig_conciliar(target_ws)
        if target_ws == ws:
            db.x("UPDATE envios SET status='cancelado' WHERE id=?", (eid2,))
        return res

    monkeypatch.setattr(conciliacao, "conciliar", _conciliar_e_cancelar)
    worker2 = pipeline.Trabalhador()
    worker2.processar(db.q("SELECT * FROM envios WHERE id=?", (eid2,), um=True))
    assert db.q("SELECT status FROM envios WHERE id=?", (eid2,), um=True)["status"] == "cancelado"


def test_conciliacao_concorrente_mesmo_ws_e_locks_distintos():
    seed.semear()
    cid = seed.criar_conta(f"Emp Conc {secrets.token_hex(4)}")
    ws_a = seed.criar_cliente("Cli Conc A", conta_id=cid)
    ws_b = seed.criar_cliente("Cli Conc B", conta_id=cid)

    conciliacao.salvar_nota(
        ws_a,
        {
            "numero": "8801",
            "cnpj_prestador": "87000001100178",
            "nome_prestador": "Prestador Teste",
            "data_emissao": "2026-08-01",
            "valor": 1500.0,
        },
        "xml",
        None,
    )
    bar = threading.Barrier(4)

    def _rodar(_i):
        bar.wait(timeout=5)
        return conciliacao.conciliar(ws_a)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_rodar, range(4)))
    assert db.q("SELECT COUNT(*) c FROM divergencias WHERE ws=?", (ws_a,), um=True)["c"] == 1

    # Locks por workspace são independentes entre si
    lock_a = conciliacao._lock_ws(ws_a)
    lock_b = conciliacao._lock_ws(ws_b)
    assert lock_a is not lock_b
    with lock_a:
        assert lock_b.acquire(blocking=False)
        lock_b.release()


def test_leituras_sqlite_concorrentes_durante_transacao_escrita():
    if db.POSTGRES:
        pytest.skip("Teste específico de WAL read-only no SQLite")
    tx_ativa = threading.Event()
    liberar_tx = threading.Event()
    leitura_concluida = threading.Event()

    def _escrita():
        def _op(_conn):
            tx_ativa.set()
            assert liberar_tx.wait(timeout=5)
            return True

        db.transacao(_op)

    t = threading.Thread(target=_escrita)
    t.start()
    assert tx_ativa.wait(timeout=5)

    # Enquanto T1 segura _lock e BEGIN IMMEDIATE, leituras concorrentes não travam
    def _ler(_i):
        res = db.q("SELECT COUNT(*) c FROM workspaces", um=True)
        assert res["c"] >= 0
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        ok = list(pool.map(_ler, range(4)))
    assert all(ok)
    leitura_concluida.set()
    liberar_tx.set()
    t.join(timeout=5)
    assert leitura_concluida.is_set()


def test_multiplos_testclient_reiniciam_trabalhador_sem_erro():
    for _ in range(2):
        with TestClient(app) as c:
            assert c.get("/api/estado").status_code == 200
            assert runtime.trabalhador.is_alive()
    assert not runtime.trabalhador.is_alive()
