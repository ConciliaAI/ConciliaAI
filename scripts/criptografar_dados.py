"""Criptografa os dados guardados por versões antigas. Leia docs/CRIPTOGRAFIA.md antes.

  python scripts/criptografar_dados.py                                         só conta o que falta
  python scripts/criptografar_dados.py --aplicar --copia-feita --sistema-parado   criptografa

A contagem não muda nenhum dado (só cria as colunas vazias que a versão nova já cria ao abrir). Pode ser rodado
de novo: o que já foi criptografado não muda. Depois de aplicar, versões antigas do sistema não leem os dados.
Com banco compartilhado, rode em cada computador que tem arquivos, com o sistema parado em todos.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import arquivos, cofre, config, db, originais, pipeline  # noqa: E402


def _pendentes(tabela: str) -> list[dict]:
    preenchido = " OR ".join(f"{c} IS NOT NULL" for c in originais.CAMPOS[tabela])
    return db.q(f"SELECT * FROM {tabela} WHERE privado IS NULL AND ({preenchido}) ORDER BY id")


def _arquivos_locais() -> list[Path]:
    """Originais e páginas deste computador (as miniaturas são apagadas e refeitas)."""
    return sorted(a for pasta in (config.DADOS / "envios", config.DADOS / "paginas") if pasta.exists()
                  for a in pasta.rglob("*") if a.is_file() and not a.name.endswith(".parcial"))


def _aberto(arq: Path) -> bool:
    with arq.open("rb") as f:
        return not cofre.cifrado(f.read(len(cofre.MAGICO)))


def contar() -> dict:
    return {**{t: len(_pendentes(t)) for t in originais.CAMPOS},
            "arquivos": sum(_aberto(a) for a in _arquivos_locais())}


def _conferir(tabela: str, rid, esperado: dict):
    atual = originais.abrir(tabela, db.q(f"SELECT * FROM {tabela} WHERE id=?", (rid,), um=True))
    if any(atual[c] != esperado[c] for c in originais.CAMPOS[tabela]):
        raise RuntimeError(f"A conferência falhou em {tabela} #{rid}. Pare e use a cópia de segurança.")


def _registros():
    for p in _pendentes("paginas"):
        e = originais.extras(p)
        originais.atualizar("paginas", p["id"], p, {
            "texto": originais.mascarar(p["texto"], e), "sinais": originais.mascarar_lista(p["sinais"], e),
            "empresa": originais.mascarar_empresa(p["empresa"])})
        _conferir("paginas", p["id"], p)
    for d in _pendentes("docs"):
        e = originais.extras(d)
        originais.atualizar("docs", d["id"], d, {
            "sinais": originais.mascarar_lista(d["sinais"], e), "motivo": originais.mascarar(d["motivo"], e),
            "empresa": originais.mascarar_empresa(d["empresa"])})
        _conferir("docs", d["id"], d)
    for n in _pendentes("notas"):
        originais.atualizar("notas", n["id"], n)
        _conferir("notas", n["id"], n)
    for f in _pendentes("documentos_fiscais"):
        visivel = originais.fiscal_visivel(json.loads(f["dados"]))
        originais.atualizar("documentos_fiscais", f["id"], f, {
            "dados": json.dumps(visivel, ensure_ascii=False),
            "emissor": originais.participante_visivel(visivel, "emitente", f["emissor"]),
            "destinatario": originais.participante_visivel(visivel, "destinatario", f["destinatario"])})
        _conferir("documentos_fiscais", f["id"], f)


def _textos_livres():
    """Textos que repetem trechos do documento. Mascarar de novo não muda o que já está protegido."""
    for d in db.q("SELECT * FROM docs"):
        try:
            dados = json.loads(d["dados"] or "null")
        except ValueError:
            dados = None
        if isinstance(dados, dict) and isinstance(dados.get("campos"), dict):
            dados["campos"] = originais.campos_visiveis(dados["campos"])
            db.x("UPDATE docs SET dados=? WHERE id=?", (json.dumps(dados, ensure_ascii=False), d["id"]))
        pipeline.indexar(d["id"], d["ws"], d["envio_id"], d["pag_ini"], d["pag_fim"])
    for tabela, coluna in (("notas", "descricao"), ("contratos", "objeto")):
        for r in db.q(f"SELECT id, {coluna}, nome_prestador FROM {tabela}"):
            db.x(f"UPDATE {tabela} SET {coluna}=?, nome_prestador=? WHERE id=?",
                 (originais.mascarar(r[coluna]), originais.mascarar_empresa(r["nome_prestador"]), r["id"]))
    for f in db.q("SELECT id, nome FROM fornecedores"):
        db.x("UPDATE fornecedores SET nome=? WHERE id=?", (originais.mascarar_empresa(f["nome"]), f["id"]))


def _criptografar_arquivos() -> list[str]:
    """Criptografa e confere cada arquivo; devolve os que o Storage não aceitou."""
    if arquivos.ativo():
        # Páginas e originais citados no banco que só existem no Storage são trazidos para cá primeiro.
        for coluna in ("img", "arquivo"):
            for r in db.q(f"SELECT DISTINCT {coluna} c FROM paginas WHERE {coluna} IS NOT NULL"):
                arquivos.local(r["c"])
    falhas = []
    for arq in _arquivos_locais():
        if _aberto(arq):
            conteudo = arq.read_bytes()
            arquivos.gravar(arq, conteudo)
            if _aberto(arq) or arquivos.ler(arq) != conteudo:
                raise RuntimeError(f"A conferência falhou em {arq.name}. Pare e use a cópia de segurança.")
        # Sobe sempre: se a rede caiu numa execução anterior, a cópia no Storage ainda pode estar aberta.
        k = arquivos.chave(arq)
        if arquivos.ativo() and k and arq.stat().st_size <= arquivos.LIMITE_BYTES and not arquivos._subir(arq, k):
            falhas.append(k)
    for mini in (config.DADOS / "miniaturas").glob("*.jpg"):
        mini.unlink()
    return falhas


def aplicar() -> list[str]:
    originais.conferir_chave()
    _registros()
    _textos_livres()
    falhas = _criptografar_arquivos()
    if not db.POSTGRES:
        # Tira do arquivo do banco os pedaços dos textos antigos (páginas livres, índice da busca e WAL).
        db.x("INSERT INTO busca(busca) VALUES('optimize')")
        with db._lock:
            db._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db._con.execute("VACUUM")
            db._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return falhas


def main(args) -> int:
    try:
        cofre._chave()
    except cofre.ErroCofre as erro:
        print(erro)
        return 1
    print("Banco:", "Postgres (DATABASE_URL)" if db.POSTGRES else config.BANCO)
    print("Arquivos:", config.DADOS, "+ Storage" if arquivos.ativo() else "")
    print("Ainda sem criptografia:", contar())
    if "--aplicar" not in args:
        print("Nenhum dado foi alterado. Para aplicar, leia docs/CRIPTOGRAFIA.md.")
        return 0
    if not {"--copia-feita", "--sistema-parado"} <= set(args):
        print("Faça e teste uma cópia de segurança, pare o sistema e use também --copia-feita --sistema-parado.")
        return 1
    falhas = aplicar()
    print("Depois:", contar())
    if falhas:
        print(f"{len(falhas)} arquivo(s) NÃO foram atualizados no Storage: a cópia de lá pode estar aberta. Rode de novo.")
        return 1
    print("Pronto. Cópias de segurança antigas continuam sem criptografia: proteja-as separadamente.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
