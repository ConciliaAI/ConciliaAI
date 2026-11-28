"""Rodízio de IAs gratuitas: quando uma acaba a cota ou cai, a próxima assume sozinha.

Provedores (na ordem padrão, os de cota maior primeiro):
  gemini      Google AI Studio   GEMINI_API_KEY       lê imagem
  groq        Groq               GROQ_API_KEY         lê imagem
  mistral     Mistral            MISTRAL_API_KEY      lê imagem
  cerebras    Cerebras           CEREBRAS_API_KEY     só texto (usa o texto do OCR)
  openrouter  OpenRouter         OPENROUTER_API_KEY   lê imagem (modelos ":free")

- Cada chave aceita várias, separadas por vírgula (GEMINI_API_KEY=chave1,chave2): cada uma é uma vaga no rodízio.
- O modelo de cada um muda com <NOME>_MODELO (ex.: GROQ_MODELO=...). A ordem muda com CONCILIA_IA_ORDEM=groq,gemini.
- Quando um provedor responde "limite" (429), "sem crédito" (402), chave inválida ou erro do servidor, ele fica
  em pausa por um tempo e o pedido vai na hora para o próximo. Só quando todos falham a página usa a leitura local.

Atenção: nos planos gratuitos os provedores podem usar o que é enviado. Só documentos de teste.
"""
import json
import os
import re
import threading
import time

TIMEOUT = float(os.environ.get("CONCILIA_IA_TIMEOUT", "60"))

PROVEDORES = {
    "gemini": {"rotulo": "Gemini", "tipo": "gemini", "modelo": "gemini-2.5-flash", "visao": True,
               "url": "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"},
    "groq": {"rotulo": "Groq", "tipo": "openai", "modelo": "meta-llama/llama-4-scout-17b-16e-instruct", "visao": True,
             "url": "https://api.groq.com/openai/v1/chat/completions"},
    "mistral": {"rotulo": "Mistral", "tipo": "openai", "modelo": "mistral-small-latest", "visao": True,
                "url": "https://api.mistral.ai/v1/chat/completions"},
    "cerebras": {"rotulo": "Cerebras", "tipo": "openai", "modelo": "gpt-oss-120b", "visao": False,
                 "url": "https://api.cerebras.ai/v1/chat/completions"},
    "openrouter": {"rotulo": "OpenRouter", "tipo": "openai", "modelo": "google/gemma-3-27b-it:free", "visao": True,
                   "url": "https://openrouter.ai/api/v1/chat/completions"},
}
ORDEM_PADRAO = ["gemini", "groq", "mistral", "cerebras", "openrouter"]


class SemIA(RuntimeError):
    """Nenhuma IA disponível (sem chave ou todas em pausa/falhando)."""


class _Falha(Exception):
    def __init__(self, motivo: str, pausa: float):
        super().__init__(motivo)
        self.motivo, self.pausa = motivo, pausa


_trava = threading.Lock()
_situacao: dict[str, dict] = {}  # por vaga: pausa_ate, motivo, sucessos, falhas, ultimo_uso


def _chaves(nome: str) -> list[str]:
    return [c.strip() for c in os.environ.get(f"{nome.upper()}_API_KEY", "").split(",") if c.strip()]


def _modelo(nome: str) -> str:
    return os.environ.get(f"{nome.upper()}_MODELO", "").strip() or PROVEDORES[nome]["modelo"]


def _ordem() -> list[str]:
    pedido = [n.strip().lower() for n in os.environ.get("CONCILIA_IA_ORDEM", "").split(",") if n.strip()]
    ordem = [n for n in pedido if n in PROVEDORES]
    return ordem + [n for n in ORDEM_PADRAO if n not in ordem]


def vagas() -> list[tuple[str, str, int]]:
    """(id da vaga, nome do provedor, índice da chave) na ordem do rodízio."""
    out = []
    for nome in _ordem():
        for i, _ in enumerate(_chaves(nome)):
            out.append((f"{nome}#{i + 1}", nome, i))
    return out


def configurada() -> bool:
    return bool(vagas())


def _sit(vid: str) -> dict:
    return _situacao.setdefault(vid, {"pausa_ate": 0.0, "motivo": None, "sucessos": 0, "falhas": 0, "ultimo_uso": None})


def estado() -> list[dict]:
    """Situação de cada vaga para a tela de configurações (sem mostrar as chaves)."""
    agora = time.time()
    out = []
    with _trava:
        for vid, nome, _ in vagas():
            s = dict(_sit(vid))
            pausa = max(0, int(s["pausa_ate"] - agora))
            out.append({"id": vid, "provedor": nome, "rotulo": PROVEDORES[nome]["rotulo"], "modelo": _modelo(nome),
                        "le_imagem": PROVEDORES[nome]["visao"], "disponivel": pausa == 0,
                        "pausa_segundos": pausa, "motivo": s["motivo"] if pausa else None,
                        "sucessos": s["sucessos"], "falhas": s["falhas"], "ultimo_uso": s["ultimo_uso"]})
    return out


def resumo() -> str:
    nomes = []
    for _, nome, _ in vagas():
        r = PROVEDORES[nome]["rotulo"]
        if r not in nomes:
            nomes.append(r)
    return " → ".join(nomes)


def gerar_json(prompt: str, schema: dict, imagem_png_b64: str | None = None) -> tuple[dict, str]:
    """Pede o JSON à primeira IA disponível. Devolve (dados, nome do provedor que respondeu)."""
    lista = vagas()
    if not lista:
        raise SemIA("nenhuma chave de IA configurada")
    erros = []
    for vid, nome, i in lista:
        with _trava:
            s = _sit(vid)
            if s["pausa_ate"] > time.time():
                erros.append(f"{PROVEDORES[nome]['rotulo']} em pausa ({s['motivo']})")
                continue
        try:
            dados = _chamar(nome, _chaves(nome)[i], prompt, schema, imagem_png_b64)
        except _Falha as f:
            with _trava:
                s = _sit(vid)
                s["falhas"] += 1
                s["motivo"] = f.motivo
                s["pausa_ate"] = time.time() + f.pausa
            erros.append(f"{PROVEDORES[nome]['rotulo']}: {f.motivo}")
            continue
        with _trava:
            s = _sit(vid)
            s["sucessos"] += 1
            s["ultimo_uso"] = time.strftime("%Y-%m-%d %H:%M:%S")
            s["pausa_ate"], s["motivo"] = 0.0, None
        return dados, nome
    raise SemIA("; ".join(erros) or "nenhuma IA respondeu")


# ------------------------------------------------------------------ chamadas
def _chamar(nome: str, chave: str, prompt: str, schema: dict, imagem: str | None) -> dict:
    import httpx

    p = PROVEDORES[nome]
    if imagem and not p["visao"]:
        imagem = None
        prompt += "\n\n(Sem imagem disponível: decida só pelo texto do OCR.)"
    try:
        if p["tipo"] == "gemini":
            return _chamar_gemini(p, _modelo(nome), chave, prompt, schema, imagem)
        return _chamar_openai(nome, p, _modelo(nome), chave, prompt, schema, imagem)
    except httpx.TimeoutException:
        raise _Falha("demorou demais para responder", 60)
    except httpx.HTTPError:
        raise _Falha("sem conexão", 60)


def _classificar(status: int, texto: str) -> _Falha:
    """Erro HTTP -> motivo e quanto tempo o provedor fica fora do rodízio."""
    t = texto.lower()
    try:
        msg = json.loads(texto)
        msg = msg.get("error", msg)
        msg = msg.get("message", str(msg)) if isinstance(msg, dict) else str(msg)
    except Exception:
        msg = texto[:160]
    msg = " ".join(str(msg).split())[:160]
    if status == 429:
        if "day" in t or "daily" in t or ("quota" in t and "minute" not in t):
            return _Falha("cota do dia esgotada", 3600)
        m = re.search(r'"retryDelay":\s*"(\d+)', texto) or re.search(r"try again in ([\d.]+)s", t)
        return _Falha("limite por minuto", max(20, float(m.group(1)) + 1) if m else 60)
    if status == 402:
        return _Falha("sem créditos", 3600)
    if status in (401, 403):
        return _Falha(f"chave recusada ({msg})", 3600)
    if status == 404:
        return _Falha(f"modelo não encontrado ({msg})", 3600)
    if status >= 500:
        return _Falha(f"erro no servidor ({status})", 60)
    return _Falha(f"erro {status} ({msg})", 300)


def _ler_json(texto: str) -> dict:
    texto = (texto or "").strip()
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto)
    try:
        d = json.loads(texto)
    except json.JSONDecodeError:
        a, b = texto.find("{"), texto.rfind("}")
        if a < 0 or b <= a:
            raise _Falha("resposta sem JSON", 0)
        try:
            d = json.loads(texto[a:b + 1])
        except json.JSONDecodeError:
            raise _Falha("JSON inválido na resposta", 0)
    if not isinstance(d, dict):
        raise _Falha("resposta fora do formato", 0)
    return d


def _schema_gemini(s):
    """JSON Schema -> subconjunto OpenAPI que o Gemini aceita (sem additionalProperties, tipos em caixa alta)."""
    if isinstance(s, list):
        return [_schema_gemini(x) for x in s]
    if not isinstance(s, dict):
        return s
    out = {}
    for k, v in s.items():
        if k == "additionalProperties":
            continue
        if k == "type" and isinstance(v, str):
            out[k] = v.upper()
        elif k == "properties":
            out[k] = {n: _schema_gemini(x) for n, x in v.items()}
        else:
            out[k] = _schema_gemini(v)
    return out


def _chamar_gemini(p, modelo, chave, prompt, schema, imagem) -> dict:
    import httpx

    partes = [{"inline_data": {"mime_type": "image/png", "data": imagem}}] if imagem else []
    partes.append({"text": prompt})
    corpo = {"contents": [{"role": "user", "parts": partes}],
             "generationConfig": {"responseMimeType": "application/json", "responseSchema": _schema_gemini(schema),
                                  "temperature": 0.1}}
    r = httpx.post(p["url"].format(modelo=modelo), headers={"x-goog-api-key": chave}, json=corpo, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise _classificar(r.status_code, r.text)
    dados = r.json()
    cand = (dados.get("candidates") or [{}])[0]
    if cand.get("finishReason") not in (None, "STOP"):
        raise _Falha(f"resposta incompleta ({cand.get('finishReason')})", 0)
    return _ler_json("".join(x.get("text", "") for x in cand.get("content", {}).get("parts", [])))


def _chamar_openai(nome, p, modelo, chave, prompt, schema, imagem) -> dict:
    """Groq, Mistral, Cerebras e OpenRouter falam o formato de chat da OpenAI."""
    import httpx

    texto = (prompt + "\n\nResponda somente com um objeto JSON válido, sem comentários, seguindo este JSON Schema:\n"
             + json.dumps(schema, ensure_ascii=False))
    conteudo = [{"type": "text", "text": texto}]
    if imagem:
        conteudo.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{imagem}"}})
    corpo = {"model": modelo, "temperature": 0.1, "response_format": {"type": "json_object"},
             "messages": [{"role": "user", "content": conteudo if imagem else texto}]}
    cab = {"Authorization": f"Bearer {chave}"}
    if nome == "openrouter":
        cab["X-Title"] = "Concilia AI"
    r = httpx.post(p["url"], headers=cab, json=corpo, timeout=TIMEOUT)
    if r.status_code == 400 and "response_format" in r.text:
        corpo.pop("response_format")  # alguns modelos não aceitam o modo JSON: o pedido no texto basta
        r = httpx.post(p["url"], headers=cab, json=corpo, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise _classificar(r.status_code, r.text)
    dados = r.json()
    if "error" in dados:  # OpenRouter às vezes responde 200 com erro do provedor por trás
        raise _classificar(int(dados["error"].get("code") or 502), json.dumps(dados))
    escolha = (dados.get("choices") or [{}])[0]
    if escolha.get("finish_reason") == "length":
        raise _Falha("resposta cortada", 0)
    return _ler_json((escolha.get("message") or {}).get("content") or "")
