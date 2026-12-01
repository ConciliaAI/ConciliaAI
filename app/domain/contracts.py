"""Contratos internos imutáveis e Portas (Protocols) entre camadas do Concilia AI."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class UsuarioAutenticado:
    """Identidade autenticada de um usuário humano na sessão."""

    usuario: str
    nome: str
    perfil: str
    conta_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: dict[str, Any]) -> UsuarioAutenticado:
        return cls(
            usuario=str(dados["usuario"]),
            nome=str(dados["nome"]),
            perfil=str(dados["perfil"]),
            conta_id=dados.get("conta_id"),
        )


@dataclass(frozen=True, slots=True)
class IntegracaoAutenticada:
    """Credencial máquina-a-máquina autenticada para a API ERP v1."""

    id: int
    ws: str
    nome: str
    permissoes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ws": self.ws,
            "nome": self.nome,
            "permissoes": list(self.permissoes),
        }

    @classmethod
    def from_dict(cls, dados: dict[str, Any]) -> IntegracaoAutenticada:
        return cls(
            id=int(dados["id"]),
            ws=str(dados["ws"]),
            nome=str(dados["nome"]),
            permissoes=tuple(dados.get("permissoes") or ()),
        )


@dataclass(frozen=True, slots=True)
class ArquivoRecebido:
    """Arquivo binário validado na borda HTTP/ERP antes da ingestão."""

    nome: str
    conteudo: bytes


@dataclass(frozen=True, slots=True)
class ResultadoIngestao:
    """Resultado consolidado da recepção/enfileiramento de um envio."""

    envio_id: int
    status: str
    documentos_aceitos: int
    documentos_xml: int
    arquivos_com_paginas: int
    paginas_enfileiradas: int
    arquivos_duplicados: int
    somente_duplicados: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: dict[str, Any]) -> ResultadoIngestao:
        return cls(
            envio_id=int(dados["envio_id"]),
            status=str(dados["status"]),
            documentos_aceitos=int(dados["documentos_aceitos"]),
            documentos_xml=int(dados["documentos_xml"]),
            arquivos_com_paginas=int(dados["arquivos_com_paginas"]),
            paginas_enfileiradas=int(dados["paginas_enfileiradas"]),
            arquivos_duplicados=int(dados["arquivos_duplicados"]),
            somente_duplicados=bool(dados["somente_duplicados"]),
        )


@dataclass(frozen=True, slots=True)
class ResultadoSubtipo:
    """Classificação heurística de subtipo documental."""

    subtipo: str
    pontuacao: int
    evidencias: tuple[str, ...]
    alternativas: tuple[str, ...]
    revisao_necessaria: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "subtipo": self.subtipo,
            "pontuacao": self.pontuacao,
            "evidencias": list(self.evidencias),
            "alternativas": list(self.alternativas),
            "revisao_necessaria": self.revisao_necessaria,
        }

    @classmethod
    def from_dict(cls, dados: dict[str, Any]) -> ResultadoSubtipo:
        return cls(
            subtipo=str(dados["subtipo"]),
            pontuacao=int(dados["pontuacao"]),
            evidencias=tuple(dados.get("evidencias") or ()),
            alternativas=tuple(dados.get("alternativas") or ()),
            revisao_necessaria=bool(dados["revisao_necessaria"]),
        )


@dataclass(frozen=True, slots=True)
class AchadoDivergencia:
    """Divergência identificada ao cruzar uma nota com contratos e aditivos."""

    regra: str
    mensagem: str
    esperado: str
    encontrado: str


@dataclass(frozen=True, slots=True)
class ResultadoConciliacao:
    """Totais apurados ao reconciliar as notas de um workspace."""

    notas: int
    com_divergencia: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@runtime_checkable
class FileStoragePort(Protocol):
    """Porta de armazenamento criptografado local e remoto (Storage)."""

    def ativo(self) -> bool: ...
    def chave(self, caminho) -> str | None: ...
    def gravar(self, caminho, conteudo: bytes) -> Any: ...
    def ler(self, caminho) -> bytes | None: ...
    def local(self, caminho) -> Path | None: ...
    def enviar(self, caminho, esperar: bool = False) -> Any: ...
    def apagar(self, caminhos) -> Any: ...


@runtime_checkable
class OCRPort(Protocol):
    """Porta de renderização de PDF/imagem e OCR local."""

    def aquecer(self) -> Any: ...
    def contar_paginas(self, caminho: str, conteudo: bytes | None = None) -> list[tuple[int, str]]: ...
    def renderizar(
        self,
        caminho: str,
        indice: int,
        origem: str,
        saida_png,
        conteudo: bytes | None = None,
    ) -> Any: ...
    def ler_imagem(self, im) -> list[dict]: ...


@runtime_checkable
class AIProviderPort(Protocol):
    """Porta do cliente de IA multimodal com proteção prévia de dados pessoais."""

    def configurada(self) -> bool: ...
    def resumo(self) -> str: ...
    def estado(self) -> list[dict]: ...
    def gerar_json(
        self,
        prompt: str,
        schema: dict,
        imagem_png_b64: str | None = None,
    ) -> tuple[dict, str]: ...


@runtime_checkable
class NotificationPort(Protocol):
    """Porta de notificações internas e canais externos (Webhook/Telegram)."""

    def listar(self, ws: str, limite: int = 30) -> dict: ...
    def canais(self) -> list[str]: ...
    def nota_com_problema(self, ws: str, achados: list[dict]) -> None: ...
