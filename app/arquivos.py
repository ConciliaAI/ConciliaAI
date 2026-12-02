"""Arquivos da plataforma (imagens das páginas e originais enviados): disco local + Storage do Supabase.

O disco continua sendo onde o OCR trabalha. Com SUPABASE_URL e a chave secreta no .env, cada arquivo
também vai para um bucket privado do Storage (em segundo plano, sem atrasar a leitura do lote), e um
computador que não tem o arquivo o busca no Storage na primeira vez que precisar. Sem essa configuração,
tudo fica só no disco, como antes.

Os arquivos são gravados criptografados (app/cofre.py), no disco e no Storage: use gravar() e ler(), nunca
write_bytes/read_bytes. Um arquivo antigo, ainda sem criptografia, continua legível até rodar
scripts/criptografar_dados.py.

No banco os arquivos são guardados pela chave relativa à pasta de dados ("paginas/12_0001.png"), que vale
em qualquer computador. Caminhos absolutos antigos ("C:/.../dados/paginas/12_0001.png") também funcionam.
"""
import logging
import os
import tempfile
import threading
import time
from weakref import WeakValueDictionary
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from . import cofre, config

log = logging.getLogger("concilia.arquivos")

PASTAS = ("paginas", "envios")  # o que vai para o Storage (miniaturas e PDFs são refeitos a partir das páginas)
LIMITE_BYTES = config.STORAGE_LIMITE_MB * 1024 * 1024
_fila = ThreadPoolExecutor(max_workers=2, thread_name_prefix="storage")
_bucket_pronto = threading.Event()
_pendentes = set()
_trava = threading.Lock()
_http_cliente = None
_http_trava = threading.Lock()

# O Windows não permite substituir um destino aberto por outra thread.
# Locks por arquivo preservam concorrência entre destinos diferentes.
_travas_arquivos: WeakValueDictionary[str, threading.RLock] = WeakValueDictionary()
_trava_registro_arquivos = threading.Lock()


def _trava_arquivo(caminho) -> threading.RLock:
    identificador = os.path.normcase(os.path.abspath(os.fspath(caminho)))
    with _trava_registro_arquivos:
        trava = _travas_arquivos.get(identificador)
        if trava is None:
            trava = threading.RLock()
            _travas_arquivos[identificador] = trava
        return trava


def ativo() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_CHAVE)


def chave(caminho) -> str | None:
    """Chave relativa à pasta de dados, a partir de paginas/ ou envios/, com barras normais."""
    if not caminho:
        return None
    partes = str(caminho).replace("\\", "/").split("/")
    for i in range(len(partes) - 1, -1, -1):
        if partes[i] in PASTAS and i < len(partes) - 1:
            return "/".join(partes[i:])
    return None


def caminho_local(c) -> Path | None:
    k = chave(c)
    return config.DADOS / k if k else (Path(c) if c else None)


# ------------------------------------------------------------------ conteúdo criptografado
def _contexto(caminho) -> str:
    """Prende o conteúdo ao próprio arquivo: copiado por cima de outro, ele não abre."""
    return f"arquivo:{chave(caminho) or Path(str(caminho)).name}"


def _gravar_atomico(destino: Path, conteudo: bytes) -> None:
    """Grava usando arquivo temporário único no mesmo diretório antes do replace atômico."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_nome = tempfile.mkstemp(
        dir=destino.parent,
        prefix=f".{destino.name}.",
        suffix=".tmp",
    )
    temporario = Path(tmp_nome)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(conteudo)
        # Antivírus e processos externos podem abrir o destino temporariamente.
        # Retentativas limitadas apenas no Windows; não ocultam erro permanente.
        for tentativa in range(6):
            try:
                os.replace(temporario, destino)
                break
            except PermissionError:
                if os.name != "nt" or tentativa == 5:
                    raise
                time.sleep(0.02 * (tentativa + 1))
    except BaseException:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def gravar(caminho, conteudo: bytes):
    """Grava criptografado. A troca é feita de uma vez: uma queda no meio não deixa o arquivo pela metade."""
    destino = Path(caminho)
    with _trava_arquivo(destino):
        _gravar_atomico(destino, cofre.cifrar(conteudo, _contexto(destino)))


def ler(caminho) -> bytes | None:
    """Conteúdo original do arquivo (do disco ou do Storage), só na memória. None se não existir."""
    arq = local(caminho)
    if not arq or not arq.exists():
        return None
    with _trava_arquivo(arq):
        conteudo = arq.read_bytes()
    aberto = cofre.decifrar(conteudo, _contexto(arq)) if cofre.cifrado(conteudo) else conteudo
    # Apenas originais com manifesto são verificados; arquivos legados não
    # ganham hash retroativo sem uma migração auditável.
    from .services import integridade_service
    integridade_service.conferir(str(arq), aberto)
    return aberto


# ------------------------------------------------------------------ HTTP do Storage
def _cabecalhos(extra=None):
    h = {"apikey": config.SUPABASE_CHAVE}
    if not config.SUPABASE_CHAVE.startswith("sb_"):
        h["Authorization"] = f"Bearer {config.SUPABASE_CHAVE}"  # chave antiga (service_role, em JWT)
    return {**h, **(extra or {})}


def _cliente_http():
    global _http_cliente
    if _http_cliente is None:
        with _http_trava:
            if _http_cliente is None:
                import httpx
                _http_cliente = httpx.Client(timeout=60)
    return _http_cliente


def _requisicao(metodo, caminho, **kw):
    """Ponto único de rede (os testes trocam esta função por um Storage em memória)."""
    url = f"{config.SUPABASE_URL.rstrip('/')}/storage/v1/{caminho}"
    return _cliente_http().request(metodo, url, headers=_cabecalhos(kw.pop("headers", None)), **kw)


def _objeto(k):
    return f"object/{config.STORAGE_BUCKET}/{quote(k)}"


def garantir_bucket():
    """Cria o bucket privado na primeira vez (idempotente)."""
    if not ativo() or _bucket_pronto.is_set():
        return
    r = _requisicao("GET", f"bucket/{config.STORAGE_BUCKET}")
    if r.status_code != 200:
        r = _requisicao("POST", "bucket", json={"id": config.STORAGE_BUCKET, "name": config.STORAGE_BUCKET,
                                                "public": False, "file_size_limit": LIMITE_BYTES})
        if r.status_code not in (200, 201) and "already exists" not in r.text.lower():
            raise RuntimeError(f"Não foi possível criar o bucket do Storage ({r.status_code}): {r.text[:200]}")
    _bucket_pronto.set()


def _subir(local: Path, k: str) -> bool:
    """Manda o arquivo como está no disco (criptografado). Devolve se o Storage aceitou."""
    try:
        with _trava_arquivo(local):
            conteudo = local.read_bytes()
        if not cofre.cifrado(conteudo):  # arquivo antigo: nunca sobe aberto
            conteudo = cofre.cifrar(conteudo, _contexto(k))
        garantir_bucket()
        r = _requisicao("POST", _objeto(k), content=conteudo,
                        headers={"Content-Type": "application/octet-stream", "x-upsert": "true"})
        if r.status_code in (200, 201):
            return True
        log.warning("Storage recusou %s (%s): %s", k, r.status_code, r.text[:200])
    except Exception as erro:  # sem rede: o arquivo continua no disco e a plataforma segue
        log.warning("Não foi possível enviar %s ao Storage: %s", k, erro)
    return False


def enviar(caminho, esperar=False):
    """Manda o arquivo para o Storage (em segundo plano). Arquivos acima do limite ficam só no disco."""
    k, local = chave(caminho), caminho_local(caminho)
    if not ativo() or not k or not local or not local.exists():
        return
    if local.stat().st_size > LIMITE_BYTES:
        log.info("%s passa de %s MB: fica só no disco.", k, config.STORAGE_LIMITE_MB)
        return
    def _concluida(t):
        with _trava:
            _pendentes.discard(t)

    tarefa = _fila.submit(_subir, local, k)
    with _trava:
        _pendentes.add(tarefa)
    tarefa.add_done_callback(_concluida)
    if esperar:
        tarefa.result()


def local(caminho) -> Path | None:
    """Caminho no disco deste computador; se o arquivo não está aqui, busca no Storage."""
    destino = caminho_local(caminho)
    if not destino:
        return None
    if destino.exists():
        return destino
    k = chave(caminho)
    if not ativo() or not k:
        return None
    try:
        r = _requisicao("GET", _objeto(k))
    except Exception as erro:
        log.warning("Não foi possível buscar %s no Storage: %s", k, erro)
        return None
    if r.status_code != 200:
        return None
    with _trava_arquivo(destino):
        if not destino.exists():
            _gravar_atomico(destino, r.content)
    return destino


def apagar(caminhos):
    """Apaga do disco e do Storage."""
    chaves = []
    for c in caminhos:
        destino = caminho_local(c)
        if destino:
            try:
                with _trava_arquivo(destino):
                    destino.unlink(missing_ok=True)
            except OSError:
                pass
        if chave(c):
            chaves.append(chave(c))
    if ativo() and chaves:
        try:
            _requisicao("DELETE", f"object/{config.STORAGE_BUCKET}", json={"prefixes": chaves})
        except Exception as erro:
            log.warning("Não foi possível apagar do Storage: %s", erro)


def aguardar():
    """Espera os envios em andamento (usado nos testes)."""
    with _trava:
        tarefas = list(_pendentes)
    for t in tarefas:
        t.result()
