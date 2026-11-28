"""Rodízio de IAs (app/ia.py): quando uma acaba a cota, a próxima responde, sem a página cair na leitura local."""
import json

import httpx
import pytest

from app import ia, notificacoes


class Resp:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo
        self.text = corpo if isinstance(corpo, str) else json.dumps(corpo)

    def json(self):
        return self._corpo if not isinstance(self._corpo, str) else json.loads(self._corpo)


def gemini_ok(dados):
    return Resp(200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(dados)}]}}]})


def openai_ok(texto):
    return Resp(200, {"choices": [{"finish_reason": "stop", "message": {"content": texto}}]})


SCHEMA = {"type": "object", "properties": {"tipo": {"type": "string"}}, "required": ["tipo"], "additionalProperties": False}


@pytest.fixture
def chaves(monkeypatch):
    ia._situacao.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "g1,g2")
    monkeypatch.setenv("MISTRAL_API_KEY", "q1")
    monkeypatch.setenv("CONCILIA_IA_ORDEM", "gemini,mistral")
    yield
    ia._situacao.clear()


def test_troca_de_ia_quando_acaba_a_cota(chaves, monkeypatch):
    chamadas = []

    def post(url, headers=None, json=None, timeout=None):
        chave = headers.get("x-goog-api-key") or headers.get("Authorization")
        chamadas.append(chave)
        if chave in ("g1", "g2"):
            return Resp(429, {"error": {"message": "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier"}})
        return openai_ok('```json\n{"tipo": "Nota fiscal"}\n```')

    monkeypatch.setattr(httpx, "post", post)
    dados, provedor = ia.gerar_json("prompt", SCHEMA, "aW1n")
    assert (dados, provedor) == ({"tipo": "Nota fiscal"}, "mistral")
    assert chamadas == ["g1", "g2", "Bearer q1"]
    # As duas chaves do Gemini ficam em pausa (cota do dia): o próximo pedido vai direto à Mistral.
    chamadas.clear()
    assert ia.gerar_json("prompt", SCHEMA)[1] == "mistral"
    assert chamadas == ["Bearer q1"]
    situacao = {v["id"]: v for v in ia.estado()}
    assert not situacao["gemini#1"]["disponivel"] and situacao["gemini#1"]["motivo"] == "cota do dia esgotada"
    assert situacao["mistral#1"]["disponivel"] and situacao["mistral#1"]["sucessos"] == 2


def test_primeira_ia_responde_e_schema_do_gemini(chaves, monkeypatch):
    enviado = {}

    def post(url, headers=None, json=None, timeout=None):
        enviado.update(json)
        return gemini_ok({"tipo": "Contrato"})

    monkeypatch.setattr(httpx, "post", post)
    assert ia.gerar_json("prompt", SCHEMA) == ({"tipo": "Contrato"}, "gemini")
    esquema = enviado["generationConfig"]["responseSchema"]
    assert esquema["type"] == "OBJECT" and "additionalProperties" not in esquema


def test_todas_fora_do_ar_avisa(chaves, monkeypatch):
    def post(*a, **k):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(ia.SemIA):
        ia.gerar_json("prompt", SCHEMA)
    assert not any(v["disponivel"] for v in ia.estado())


def test_sem_chave_nao_tem_ia():
    assert not ia.configurada()
    with pytest.raises(ia.SemIA):
        ia.gerar_json("prompt", SCHEMA)


def test_aviso_externo_de_nota_com_problema(monkeypatch):
    enviados = []
    monkeypatch.setenv("CONCILIA_WEBHOOK_URL", "https://exemplo.invalid/webhook")
    monkeypatch.setattr(notificacoes, "_enviar", lambda texto: enviados.append(texto))

    class ThreadNaHora:
        def __init__(self, target, args, daemon):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(notificacoes.threading, "Thread", ThreadNaHora)
    notificacoes.nota_com_problema("horizonte", [{"numero": "777", "prestador": "Limpeza Brilho ME",
                                                  "titulo": "Fornecedor sem contrato", "mensagem": "CNPJ sem contrato",
                                                  "severidade": "critica"}])
    assert len(enviados) == 1 and "Nota 777" in enviados[0] and "sem contrato" in enviados[0]
