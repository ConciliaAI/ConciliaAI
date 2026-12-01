"""Notificações: nota com problema, envio que falhou, dúvida da leitura e IA fora do ar.

- No sistema: o sino do topo lista o que precisa de atenção (montado a partir dos dados, sem tabela nova).
- Fora do sistema (opcional), quando a conferência acha uma nota com problema nova:
    CONCILIA_WEBHOOK_URL   Discord, Slack, Google Chat, Teams ou qualquer URL que aceite JSON
    TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID   mensagem no Telegram
  O envio roda em segundo plano: se o destino estiver fora do ar, a conferência não para.
"""
import os
import threading

from . import db

SEVERIDADE = {"critica": 0, "alta": 1, "media": 2, "baixa": 3, "info": 4}
_semaforo_envio = threading.BoundedSemaphore(4)


def listar(ws: str, limite: int = 30) -> dict:
    from . import conciliacao, config, ia

    itens = []
    for d in db.q("""SELECT d.id, d.regra, d.severidade, d.mensagem, d.esperado, d.encontrado, d.criado_em,
                            n.numero, n.nome_prestador, n.valor
                     FROM divergencias d JOIN notas n ON n.id=d.nota_id
                     WHERE d.ws=? AND d.status='aberta' ORDER BY d.id DESC LIMIT ?""", (ws, limite)):
        titulo = conciliacao.REGRAS.get(d["regra"], (d["regra"], ""))[0]
        nota = f"Nota {d['numero']}" if d["numero"] else "Nota sem número"
        itens.append({"id": f"div-{d['id']}", "tipo": "nota", "severidade": d["severidade"] or "media",
                      "titulo": f"{nota}: {titulo}",
                      "mensagem": " · ".join(x for x in (d["nome_prestador"], d["mensagem"]) if x),
                      "quando": d["criado_em"], "link": "#revisao"})
    for e in db.q("SELECT id, nome, erro, terminado_em, criado_em FROM envios WHERE ws=? AND status='falhou' "
                  "ORDER BY id DESC LIMIT 5", (ws,)):
        itens.append({"id": f"env-{e['id']}", "tipo": "envio", "severidade": "alta",
                      "titulo": f"Envio #{e['id']} parou", "mensagem": e["erro"] or e["nome"] or "",
                      "quando": e["terminado_em"] or e["criado_em"], "link": "#enviar"})
    duvidas = db.q("SELECT COUNT(*) c, MAX(id) m FROM docs WHERE ws=? AND status='revisao'", (ws,), um=True)
    if duvidas and duvidas["c"]:
        itens.append({"id": f"rev-{duvidas['m']}-{duvidas['c']}", "tipo": "revisao", "severidade": "media",
                      "titulo": f"{duvidas['c']} documento(s) esperando conferência humana",
                      "mensagem": "A leitura ficou com dúvida sobre o tipo ou onde o documento começa.",
                      "quando": None, "link": "#revisao"})
    if config.ia_configurada():
        vagas = ia.estado()
        if vagas and not any(v["disponivel"] for v in vagas):
            itens.append({"id": "ia-pausa", "tipo": "ia", "severidade": "info",
                          "titulo": "IA em pausa",
                          "mensagem": "As páginas estão sendo lidas pelo OCR local até a IA voltar.",
                          "quando": None, "link": "#config"})
    itens.sort(key=lambda i: i["quando"] or "", reverse=True)  # mais recentes primeiro...
    itens.sort(key=lambda i: SEVERIDADE.get(i["severidade"], 9))  # ...dentro de cada gravidade
    return {"itens": itens, "total": len(itens),
            "notas_com_problema": sum(1 for i in itens if i["tipo"] == "nota"),
            "externo": canais()}


def canais() -> list[str]:
    out = []
    if os.environ.get("CONCILIA_WEBHOOK_URL", "").strip():
        out.append("webhook")
    if os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip():
        out.append("telegram")
    return out


def nota_com_problema(ws: str, achados: list[dict]) -> None:
    """Avisa fora do sistema sobre divergências novas. achados: [{numero, prestador, titulo, mensagem, severidade}]."""
    if not achados or not canais():
        return
    try:
        w = db.q("SELECT nome FROM workspaces WHERE id=?", (ws,), um=True)
    except Exception:
        w = None
    cliente = (w["nome"] if w else None) or ws
    linhas = [f"⚠️ Concilia AI · {cliente}: {len(achados)} nota(s) com problema"]
    for a in achados[:10]:
        nota = f"Nota {a['numero']}" if a.get("numero") else "Nota sem número"
        linhas.append(f"• {nota} ({a.get('prestador') or 'fornecedor não identificado'}): {a['titulo']}. {a.get('mensagem') or ''}".strip())
    if len(achados) > 10:
        linhas.append(f"… e mais {len(achados) - 10}. Veja na Revisão humana.")
    texto = "\n".join(linhas)
    threading.Thread(target=_disparar, args=(texto,), daemon=True).start()


def _disparar(texto: str) -> None:
    with _semaforo_envio:
        _enviar(texto)


def _enviar(texto: str) -> None:
    import httpx

    url = os.environ.get("CONCILIA_WEBHOOK_URL", "").strip()
    if url:
        try:
            # "content" serve ao Discord; "text" ao Slack, Google Chat e Teams (webhook de entrada).
            httpx.post(url, json={"content": texto[:1900], "text": texto}, timeout=15)
        except Exception:
            pass
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if token and chat:
        try:
            httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat, "text": texto[:4000]}, timeout=15)
        except Exception:
            pass
