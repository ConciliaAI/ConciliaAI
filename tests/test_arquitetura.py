"""Testes automatizados das fronteiras arquiteturais (ARQ. 02)."""
import ast
import secrets
from pathlib import Path

from fastapi.testclient import TestClient

from app import auth, db, fiscal, main, originais, seed
from app.main import app

RAIZ_APP = Path(__file__).resolve().parent.parent / "app"


def _imports_do_arquivo(caminho: Path) -> list[tuple[str | None, list[str]]]:
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    saida = []
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            saida.append((None, [alias.name for alias in no.names]))
        elif isinstance(no, ast.ImportFrom):
            saida.append((no.module, [alias.name for alias in no.names]))
    return saida


def test_services_nao_importam_fastapi_nem_starlette():
    pasta = RAIZ_APP / "services"
    arquivos = sorted(pasta.glob("*.py"))
    assert len(arquivos) >= 10
    for caminho in arquivos:
        for mod, nomes in _imports_do_arquivo(caminho):
            raiz_mod = (mod or "").split(".")[0]
            assert raiz_mod not in ("fastapi", "starlette"), f"{caminho.name} importou {mod}"
            for nome in nomes:
                assert nome.split(".")[0] not in ("fastapi", "starlette"), f"{caminho.name} importou {nome}"


def test_routers_nao_acessam_db_diretamente():
    pasta = RAIZ_APP / "api" / "routers"
    arquivos = sorted(p for p in pasta.glob("*.py") if p.name != "__init__.py")
    assert len(arquivos) >= 9
    for caminho in arquivos:
        fonte = caminho.read_text(encoding="utf-8")
        for mod, nomes in _imports_do_arquivo(caminho):
            assert mod != "app.db" and not (mod or "").endswith(".db"), f"{caminho.name} importou {mod}"
            assert "db" not in nomes, f"{caminho.name} importou db de {mod}"
        arvore = ast.parse(fonte)
        for no in ast.walk(arvore):
            if isinstance(no, ast.Attribute) and isinstance(no.value, ast.Name) and no.value.id == "db":
                assert no.attr not in ("q", "x", "transacao"), f"{caminho.name} acessou db.{no.attr}"


def test_main_enxuto_com_fachadas_de_compatibilidade():
    linhas = (RAIZ_APP / "main.py").read_text(encoding="utf-8").splitlines()
    assert len(linhas) < 150
    for simbolo in (
        "app",
        "create_app",
        "_DONO",
        "PUBLICAS",
        "SEM_RECURSO",
        "_decidir",
        "_CsvSeguro",
        "_destacar",
        "trabalhador",
        "workspace_da_conta",
    ):
        assert hasattr(main, simbolo), simbolo


def test_get_fornecedores_e_idempotente_sem_escrita_no_banco():
    seed.semear()
    cid = seed.criar_conta(f"Empresa Arq {secrets.token_hex(4)}")
    ws = seed.criar_cliente("Cliente Arq", conta_id=cid)
    login = f"adm_arq_{secrets.token_hex(4)}"
    auth.criar_usuario(cid, login, "Admin Arq", "senha-segura-1", "admin")

    cnpj = "87000001100178"
    db.x(
        "INSERT INTO fornecedores(ws, cnpj, nome, cadastro, criado_em) VALUES(?,?,?,'manual',?)",
        (ws, cnpj, "Fornecedor Arq ME", db.agora()),
    )
    eid = db.x("INSERT INTO envios(ws, nome, status, total) VALUES(?,'contrato.pdf','concluido',1)", (ws,))
    texto = (
        "CONTRATO DE PRESTACAO DE SERVICOS\n"
        f"CNPJ contratada: {fiscal.fmt_cnpj(cnpj)}\n"
        "Valor mensal: R$ 2.500,00\n"
    )
    originais.inserir("paginas", {"envio_id": eid, "n": 1, "status": "feita"}, {"texto": texto}, {"texto": texto})
    did = originais.inserir(
        "docs",
        {
            "envio_id": eid,
            "ws": ws,
            "tipo": fiscal.TIPO_CONTRATO,
            "conf": 60,
            "pag_ini": 1,
            "pag_fim": 1,
            "status": "revisao",
            "criado_em": db.agora(),
        },
        {"pessoa": None},
    )

    with TestClient(app) as c:
        assert c.post("/api/login", json={"usuario": login, "senha": "senha-segura-1"}).status_code == 200
        r = c.get(f"/api/ws/{ws}/fornecedores")
        assert r.status_code == 200
        dados = r.json()
        assert len(dados) == 1
        assert dados[0]["contrato_em_duvida"] == did

    doc_pos = db.q("SELECT dados FROM docs WHERE id=?", (did,), um=True)
    assert doc_pos["dados"] is None


def test_domain_e_puro_sem_dependencias_externas_ou_de_infra():
    pasta = RAIZ_APP / "domain"
    arquivos = sorted(pasta.glob("*.py"))
    assert len(arquivos) >= 6
    proibidos_raiz = {"fastapi", "starlette", "sqlite3", "psycopg", "httpx", "PIL", "pymupdf", "fitz"}
    proibidos_app = {
        "api", "services", "db", "arquivos", "integrations", "ocr", "ia", "originais", "cofre", "config"
    }
    for caminho in arquivos:
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                for alias in no.names:
                    partes = alias.name.split(".")
                    assert partes[0] not in proibidos_raiz, f"{caminho.name} importou {alias.name}"
                    if partes[0] == "app" and len(partes) > 1:
                        assert partes[1] not in proibidos_app, f"{caminho.name} importou {alias.name}"
            elif isinstance(no, ast.ImportFrom):
                if no.level >= 2 and no.module:
                    assert no.module.split(".")[0] not in proibidos_app, (
                        f"{caminho.name} importou relativo {no.module}"
                    )
                    continue
                if no.level == 1 and not no.module:
                    for alias in no.names:
                        assert alias.name not in proibidos_app, f"{caminho.name} importou .{alias.name}"
                    continue
                mod = no.module or ""
                partes = mod.split(".")
                assert partes[0] not in proibidos_raiz, f"{caminho.name} importou {mod}"
                if partes[0] == "app" and len(partes) > 1:
                    assert partes[1] not in proibidos_app, f"{caminho.name} importou {mod}"


def test_services_nao_acessam_membros_privados_de_conciliacao():
    pasta = RAIZ_APP / "services"
    for caminho in sorted(pasta.glob("*.py")):
        fonte = caminho.read_text(encoding="utf-8")
        arvore = ast.parse(fonte)
        for no in ast.walk(arvore):
            if isinstance(no, ast.Attribute) and isinstance(no.value, ast.Name) and no.value.id == "conciliacao":
                assert not no.attr.startswith("_"), f"{caminho.name} acessou conciliacao.{no.attr}"


def test_routers_e_admin_nao_usam_corpo_dict_sem_dto():
    alvos = sorted(p for p in (RAIZ_APP / "api" / "routers").glob("*.py") if p.name != "__init__.py")
    alvos.append(RAIZ_APP / "integrations" / "admin.py")
    for caminho in alvos:
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for arg in no.args.args + no.args.kwonlyargs:
                    if arg.arg == "corpo" and arg.annotation is not None:
                        texto_anotacao = ast.unparse(arg.annotation)
                        assert "dict" not in texto_anotacao.lower(), (
                            f"{caminho.name}:{no.name} ainda usa {arg.arg}: {texto_anotacao}"
                        )
