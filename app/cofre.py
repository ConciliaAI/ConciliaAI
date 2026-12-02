"""Criptografia dos dados guardados (AES-256-GCM), no banco e nos arquivos.

- A chave vem de CONCILIA_CHAVE_DADOS (32 bytes em base64) e nunca fica no banco nem na pasta de dados.
  Sem ela, o sistema não abre. Se ela for perdida, os dados criptografados não podem ser recuperados.
- Cada gravação usa um nonce novo. O contexto (tabela e registro, ou o nome do arquivo) é autenticado:
  um conteúdo alterado, ou copiado para outro registro ou arquivo, não abre.
- Isto protege os dados guardados. Quem pode ver o original é decidido nas rotas (app/main.py); a proteção
  no caminho (TLS/HTTPS) é outra camada.
"""
import base64
import binascii
import hashlib
import os
import secrets
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .core.errors import ErrorCode, InfrastructureError

VARIAVEL = "CONCILIA_CHAVE_DADOS"
MAGICO = b"CONCILIA\x01"  # começo de todo conteúdo criptografado; o último byte é a versão do formato
_ID, _NONCE = 8, 12
_CABECALHO = len(MAGICO) + _ID + _NONCE


class ErroCofre(InfrastructureError):
    """Chave ausente ou errada, ou conteúdo alterado. A mensagem nunca traz o dado nem a chave."""

    default_code = ErrorCode.VAULT_ERROR
    default_status_code = 500


def nova_chave() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


@lru_cache(maxsize=4)
def _abrir_chave(valor: str) -> tuple[bytes, AESGCM]:
    try:
        chave = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        chave = b""
    if len(chave) != 32:
        raise ErroCofre(f"{VARIAVEL} precisa ter 32 bytes em base64. Veja docs/CRIPTOGRAFIA.md.")
    return hashlib.sha256(b"concilia-id-da-chave" + chave).digest()[:_ID], AESGCM(chave)


def _chave() -> tuple[bytes, AESGCM]:
    valor = os.environ.get(VARIAVEL, "").strip()
    if not valor:
        raise ErroCofre(f"Falta {VARIAVEL} no .env. Veja docs/CRIPTOGRAFIA.md.")
    return _abrir_chave(valor)


def cifrado(conteudo: bytes) -> bool:
    return conteudo.startswith(MAGICO)


def cifrar(conteudo: bytes, contexto: str) -> bytes:
    id_chave, aes = _chave()
    cabecalho = MAGICO + id_chave + secrets.token_bytes(_NONCE)
    return cabecalho + aes.encrypt(cabecalho[-_NONCE:], conteudo, cabecalho + contexto.encode())


def decifrar(conteudo: bytes, contexto: str) -> bytes:
    if not cifrado(conteudo) or len(conteudo) < _CABECALHO + 16:
        raise ErroCofre("Conteúdo criptografado inválido ou incompleto.")
    id_chave, aes = _chave()
    cabecalho = conteudo[:_CABECALHO]
    if cabecalho[len(MAGICO):len(MAGICO) + _ID] != id_chave:
        raise ErroCofre(f"Estes dados foram criptografados com outra chave. Confira {VARIAVEL}.")
    try:
        return aes.decrypt(cabecalho[-_NONCE:], conteudo[_CABECALHO:], cabecalho + contexto.encode())
    except InvalidTag:
        raise ErroCofre("O conteúdo criptografado foi alterado ou não pertence a este registro.") from None


def cifrar_texto(texto: str, contexto: str) -> str:
    return base64.b64encode(cifrar(texto.encode(), contexto)).decode()


def decifrar_texto(valor: str, contexto: str) -> str:
    try:
        conteudo = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        raise ErroCofre("Conteúdo criptografado inválido ou incompleto.") from None
    return decifrar(conteudo, contexto).decode()
