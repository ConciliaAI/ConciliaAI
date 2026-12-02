"""DADOS.01 — manifesto verificável dos arquivos originais de cada envio.

Hash sobre bytes abertos antes da cifragem, associado ao caminho interno.
Registros antigos sem manifesto continuam acessíveis e não são inferidos
automaticamente. Somente novos arquivos ingressados recebem compromisso.
"""
from __future__ import annotations

import hashlib

from .. import db
from .. import arquivos as armazenamento
from ..core.errors import DomainValidationError


def registrar(ws: str, envio_id: int, caminho: str, nome: str, conteudo: bytes) -> dict:
    if not isinstance(conteudo, bytes):
        raise TypeError("Conteúdo original precisa estar em bytes.")
    caminho = armazenamento.chave(caminho) or caminho
    sha = hashlib.sha256(conteudo).hexdigest()
    tamanho = len(conteudo)
    def gravar(_conn):
        anterior = db.q("SELECT * FROM manifestos_originais WHERE caminho=?", (caminho,), um=True)
        if anterior:
            if anterior["sha256"] != sha or anterior["tamanho"] != tamanho or anterior["ws"] != ws:
                raise DomainValidationError("Original já registrado com conteúdo divergente.")
            return anterior
        db.x("""INSERT INTO manifestos_originais
            (caminho,ws,envio_id,nome,sha256,tamanho,criado_em)
            VALUES(?,?,?,?,?,?,?)""", (caminho, ws, envio_id, nome, sha, tamanho, db.agora()))
        return db.q("SELECT * FROM manifestos_originais WHERE caminho=?", (caminho,), um=True)
    return db.transacao(gravar)


def conferir(caminho: str, conteudo: bytes) -> bool:
    """Retorna True para originais com manifesto válido; False para legados sem manifesto.

    Falha fechada caso o hash ou tamanho não corresponda, inclusive após leitura
    do Storage e decifragem. Não registra dados sigilosos no erro.
    """
    caminho = armazenamento.chave(caminho) or caminho
    m = db.q("SELECT sha256,tamanho FROM manifestos_originais WHERE caminho=?",
             (caminho,), um=True)
    if m is None:
        return False
    if len(conteudo) != int(m["tamanho"]) or (
        hashlib.sha256(conteudo).hexdigest() != m["sha256"]
    ):
        raise DomainValidationError("Falha na integridade do arquivo original.")
    return True


def listar(ws: str, envio_id: int) -> list[dict]:
    return db.q("""SELECT caminho,nome,sha256,tamanho,criado_em
                FROM manifestos_originais WHERE ws=? AND envio_id=?
                ORDER BY caminho""", (ws, envio_id))
