"""Separa o original privado da cópia protegida de cada registro.

As colunas comuns guardam só a cópia protegida (ou ficam vazias). O original vai, criptografado, para a
coluna "privado" do mesmo registro. Por isso uma consulta comum nunca traz o original: só abrir() traz, e
ele é usado pelo processamento interno e pelas rotas que exigem perfil, motivo e registro do acesso.

Registros antigos, sem "privado", continuam legíveis até rodar scripts/criptografar_dados.py. As rotas
mascaram o texto de novo ao mostrar, então um registro antigo também não aparece aberto.
"""
import json
import re

from . import anonimizar, cofre, db

CAMPOS = {
    "paginas": ("texto", "linhas", "sensiveis", "pessoa", "cpf"),
    "docs": ("sensiveis", "pessoa", "cpf"),
    "notas": ("xml",),
    "documentos_fiscais": ("dados",),
}


def _contexto(tabela, rid):
    return f"{tabela}:{int(rid)}"


def conferir_chave():
    """Não deixa o sistema abrir sem chave, ou com uma chave diferente da usada neste banco."""
    r = db.q("SELECT valor FROM cofre WHERE id='conferencia'", um=True)
    if not r:
        db.inserir_se_novo("INSERT OR IGNORE INTO cofre(id, valor) VALUES('conferencia', ?)",
                           (cofre.cifrar_texto("ok", "conferencia"),))
        r = db.q("SELECT valor FROM cofre WHERE id='conferencia'", um=True)
    cofre.decifrar_texto(r["valor"], "conferencia")


# ------------------------------------------------------------------ original
def abrir(tabela: str, registro):
    """Devolve o registro (ou a lista) com os campos originais. A consulta precisa trazer id e privado."""
    if registro is None:
        return None
    if isinstance(registro, list):
        return [abrir(tabela, r) for r in registro]
    if not registro["privado"]:
        return dict(registro)  # registro antigo, ainda sem criptografia
    return {**registro, **json.loads(cofre.decifrar_texto(registro["privado"], _contexto(tabela, registro["id"])))}


def paginas(envio_id, ini=None, fim=None) -> list[dict]:
    """Páginas originais do envio, em ordem (todas ou um intervalo)."""
    if ini is None:
        return abrir("paginas", db.q("SELECT * FROM paginas WHERE envio_id=? ORDER BY n", (envio_id,)))
    return abrir("paginas", db.q("SELECT * FROM paginas WHERE envio_id=? AND n BETWEEN ? AND ? ORDER BY n",
                                 (envio_id, ini, fim)))


def pagina_anterior(envio_id, n) -> dict | None:
    p = abrir("paginas", db.q("SELECT * FROM paginas WHERE envio_id=? AND n=?", (envio_id, n - 1), um=True))
    return {k: p[k] for k in ("tipo", "pessoa", "cpf")} if p else None


# ------------------------------------------------------------------ gravação
def _valores(tabela: str, rid, originais: dict, visiveis: dict) -> dict:
    """O que vai para o banco: o original criptografado e só a cópia protegida nas colunas comuns."""
    privado = {c: originais.get(c) for c in CAMPOS[tabela]}
    return {**{c: None for c in CAMPOS[tabela]}, **visiveis,
            "privado": cofre.cifrar_texto(json.dumps(privado, ensure_ascii=False), _contexto(tabela, rid))}


def _atualizar(executar, tabela: str, rid, valores: dict):
    executar(f"UPDATE {tabela} SET {', '.join(c + '=?' for c in valores)} WHERE id=?", (*valores.values(), rid))


def atualizar(tabela: str, rid, originais: dict, visiveis: dict | None = None):
    _atualizar(db.x, tabela, rid, _valores(tabela, rid, originais, visiveis or {}))


def inserir(tabela: str, campos: dict, originais: dict, visiveis: dict | None = None,
            ignorar: bool = False) -> int | None:
    """INSERT e original na mesma transação: o dado aberto nunca é gravado, e o registro nunca fica pela metade.
    visiveis entra já no INSERT (colunas obrigatórias, como documentos_fiscais.dados).
    ignorar: se o registro já existir (UNIQUE), não grava nada e devolve None."""
    visiveis = visiveis or {}
    todos = {**campos, **visiveis}

    def gravar(con):
        cur = con.execute(f"INSERT {'OR IGNORE ' if ignorar else ''}INTO {tabela}({', '.join(todos)}) "
                          f"VALUES({', '.join('?' * len(todos))})", tuple(todos.values()))
        if cur.rowcount != 1:
            return None
        rid = cur.lastrowid
        _atualizar(con.execute, tabela, rid, _valores(tabela, rid, originais, visiveis))
        return rid
    return db.transacao(gravar)


# ------------------------------------------------------------------ cópia protegida
def extras(registro: dict) -> list[dict]:
    """Trechos já conhecidos do registro original: os marcados na leitura, a pessoa e o CPF."""
    try:
        saida = [e for e in json.loads(registro.get("sensiveis") or "[]") if isinstance(e, dict)]
    except (ValueError, TypeError):
        saida = []
    for categoria, campo in (("nome", "pessoa"), ("cpf", "cpf")):
        if registro.get(campo):
            saida.append({"categoria": categoria, "trecho": registro[campo]})
    return saida


def mascarar(texto, conhecidos=()):
    return anonimizar.mascarar_texto(texto, anonimizar.TODAS, list(conhecidos)) if texto else texto


def mascarar_empresa(nome):
    """Razão social fica visível (é usada na conferência), mas a de MEI costuma trazer o CPF da pessoa."""
    return anonimizar.mascarar_texto(nome, ["cpf"]) if nome else nome


def mascarar_lista(valor_json, conhecidos=()):
    """Lista de frases em JSON (sinais da leitura) com os dados escondidos."""
    try:
        itens = json.loads(valor_json or "[]")
    except (ValueError, TypeError):
        return valor_json
    return json.dumps([mascarar(i, conhecidos) if isinstance(i, str) else i for i in itens], ensure_ascii=False)


def campos_visiveis(campos: dict) -> dict:
    """Campos lidos do documento: os textos livres e os nomes de empresa saem protegidos."""
    saida = dict(campos)
    for c in ("descricao", "objeto"):
        if isinstance(saida.get(c), str):
            saida[c] = mascarar(saida[c])
    if isinstance(saida.get("nome_prestador"), str):
        saida["nome_prestador"] = mascarar_empresa(saida["nome_prestador"])
    return saida


def texto_visivel(envio_id, ini, fim) -> str:
    """Cópia protegida do documento. Mascara de novo: cobre registros antigos e nomes de outras páginas."""
    pags = paginas(envio_id, ini, fim)
    conhecidos = [e for p in pags for e in extras(p)]
    return mascarar("\n\n".join(p["texto"] or "" for p in pags), conhecidos)


_LIVRES = {"sha256", "caminho_xml", "chave_acesso", "regra", "severidade"}
_ENDERECO = {"logradouro", "numero", "complemento", "bairro", "cep"}


def _proteger_no(valor, chave=""):
    if isinstance(valor, list):
        return [_proteger_no(v, chave) for v in valor]
    if isinstance(valor, dict):
        # Participante sem CNPJ é tratado como pessoa física.
        pessoa = "nome" in valor and "cnpj" in valor and not valor["cnpj"]
        transportador = "nome_transportador" in valor and not valor.get("cnpj_transportador")
        saida = {}
        for k, v in valor.items():
            if v and (str(k).lower() == "cpf" or (chave == "endereco" and k in _ENDERECO)
                      or (pessoa and k in ("nome", "fantasia", "ie", "inscricao_estadual"))
                      or (transportador and k == "nome_transportador")):
                saida[k] = anonimizar.etiqueta("cpf" if str(k).lower() == "cpf" else
                                               "endereco" if chave == "endereco" else "nome")
            else:
                saida[k] = _proteger_no(v, str(k))
        return saida
    if isinstance(valor, str) and chave not in _LIVRES and re.search(r"[A-Za-zÀ-ÿ]", valor):
        return mascarar(valor)
    return valor


def fiscal_visivel(dados: dict) -> dict:
    """Nota de produto ou transporte (XML ou DANFE) com os dados pessoais escondidos."""
    saida = _proteger_no(dados)
    # A rastreabilidade repete os valores lidos: o que foi escondido nos campos some dela também.
    campos, visiveis = dados.get("campos") or {}, saida.get("campos") or {}
    for nome, origem in (saida.get("proveniencia") or {}).items():
        antes, depois = campos, visiveis
        for parte in nome.split("."):
            antes = antes.get(parte) if isinstance(antes, dict) else None
            depois = depois.get(parte) if isinstance(depois, dict) else None
        if antes is not None and antes != depois and isinstance(origem, dict):
            origem["valor_original"] = depois
    return saida


def participante_visivel(dados_visiveis: dict, papel: str, nome):
    """Nome do emitente ou destinatário para a lista (escondido quando é pessoa física)."""
    parte = (dados_visiveis.get("campos") or {}).get(papel)
    return parte.get("nome") if isinstance(parte, dict) and nome else nome
