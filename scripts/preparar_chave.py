"""Cria a chave de criptografia no .env na primeira vez (chamado pelo iniciar.bat e pelo iniciar.sh).

Nunca mostra nem troca uma chave que já existe. Também não cria uma chave quando isso poderia separar o sistema
dos dados: banco compartilhado (todos usam a mesma chave) ou banco que já tem dados criptografados.
Para criar a primeira chave de um banco compartilhado: python scripts/preparar_chave.py --criar
"""
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cofre, config  # noqa: E402  (config lê o .env)


def _banco_ja_usa_chave(banco: Path) -> bool:
    if not banco.exists():
        return False
    with closing(sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro", uri=True)) as con:
        tem = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cofre'").fetchone()
        return bool(tem and con.execute("SELECT 1 FROM cofre").fetchone())


def preparar(criar: bool = False, env: Path | None = None) -> str | None:
    """Devolve a mensagem de erro, ou None se a chave está pronta."""
    env = env or config.BASE / ".env"
    if os.environ.get(cofre.VARIAVEL, "").strip():
        try:
            cofre._chave()
        except cofre.ErroCofre as erro:
            return str(erro)
        return None
    if config.BANCO_URL.startswith(("postgres://", "postgresql://")) and not criar:
        return (f"O banco é compartilhado: peça {cofre.VARIAVEL} a quem cuida do servidor, por um canal seguro, "
                "e coloque no .env. Veja docs/CRIPTOGRAFIA.md.")
    if not config.BANCO_URL.startswith(("postgres://", "postgresql://")) and _banco_ja_usa_chave(config.BANCO):
        return (f"Este banco já foi aberto com uma chave, mas falta {cofre.VARIAVEL} no .env. "
                "Recupere a chave da sua cópia: uma chave nova não abre os dados.")
    texto = env.read_text(encoding="utf-8") if env.exists() else ""
    # Linha vazia deixada pelo .env.exemplo: sai para não haver duas.
    linhas = [ln for ln in texto.splitlines() if ln.split("=", 1)[0].strip() != cofre.VARIAVEL]
    linhas += ["", "# Criptografia dos dados guardados. Guarde uma cópia segura, longe da cópia dos dados:",
               "# sem esta chave, os documentos não podem ser recuperados.", f"{cofre.VARIAVEL}={cofre.nova_chave()}", ""]
    temporario = env.with_name(env.name + ".parcial")
    descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(descritor, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    temporario.replace(env)
    print(f"Chave de criptografia criada em {env.name}. Guarde uma cópia segura: sem ela, os documentos se perdem.")
    return None


if __name__ == "__main__":
    erro = preparar("--criar" in sys.argv)
    if erro:
        sys.exit(erro)
