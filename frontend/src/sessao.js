// SEG.03b: sessão HttpOnly, sem tokens no armazenamento do navegador.
import { api } from './api.js'

const NOME_TRAVA = 'concilia:sessao:renovar'
const NOME_CANAL = 'concilia:sessao:eventos'
const SINAL = 'concilia:sessao:sinal'
const RETENTAR = 60000

export function criarGerenciadorSessao({ aoExpirar, cliente = api, ambiente = globalThis } = {}) {
  const janela = ambiente.window || ambiente
  const documento = ambiente.document
  let storage = null
  try { storage = janela.localStorage } catch { /* modo privado / sem permissão */ }
  const canal = janela.BroadcastChannel ? new janela.BroadcastChannel(NOME_CANAL) : null
  let ativo = false
  let encerrado = false
  let temporizador = null
  let pendente = null

  function agendar(ms) {
    if (!ativo || encerrado) return
    if (temporizador !== null) janela.clearTimeout(temporizador)
    temporizador = janela.setTimeout(() => { void verificar() }, Math.max(ms, 1000))
  }
  function parar() {
    ativo = false
    if (temporizador !== null) janela.clearTimeout(temporizador)
    temporizador = null
    janela.removeEventListener?.('online', verificar)
    janela.removeEventListener?.('storage', receberStorage)
    documento?.removeEventListener?.('visibilitychange', aoVisivel)
    canal?.close()
  }
  function expirar() {
    if (encerrado) return
    encerrado = true
    parar()
    aoExpirar?.()
  }
  function sinalizar(tipo) {
    const evento = { tipo, id: janela.crypto?.randomUUID?.() || String(Math.random()) }
    try { canal?.postMessage(evento) } catch { /* ignorar */ }
    try { storage?.setItem(SINAL, JSON.stringify(evento)) } catch { /* ignorar */ }
  }
  function receber(evento) {
    if (!ativo || encerrado) return
    if (evento?.tipo === 'sair') expirar()
    else if (evento?.tipo === 'renovada') agendar(1000)
  }
  function receberStorage(evento) {
    if (evento.key !== SINAL || !evento.newValue) return
    try { receber(JSON.parse(evento.newValue)) } catch { /* ignorar */ }
  }
  function aoVisivel() {
    if (!documento?.hidden) void verificar()
  }
  async function exclusivo(tarefa) {
    if (janela.navigator?.locks?.request) {
      return janela.navigator.locks.request(NOME_TRAVA, { mode: 'exclusive' }, tarefa)
    }
    // Fallback com lease. O servidor rejeita a reutilização concorrente do SID.
    const id = String(Math.random()) + String(Date.now())
    if (!storage) return tarefa()
    let dono = false
    try {
      const atual = JSON.parse(storage?.getItem(NOME_TRAVA) || 'null')
      if (atual?.ate > Date.now()) return false
      storage?.setItem(NOME_TRAVA, JSON.stringify({ id, ate: Date.now() + 20000 }))
      dono = JSON.parse(storage?.getItem(NOME_TRAVA) || 'null')?.id === id
      if (!dono) return false
      return await tarefa()
    } catch (erro) {
      if (!dono && (erro?.name === 'SecurityError' || erro?.name === 'QuotaExceededError')) {
        return tarefa()
      }
      throw erro
    } finally {
      if (dono) {
        try {
          if (JSON.parse(storage?.getItem(NOME_TRAVA) || 'null')?.id === id) {
            storage.removeItem(NOME_TRAVA)
          }
        } catch { /* ignorar */ }
      }
    }
  }
  function agendarPrazos(info) {
    const agora = Date.now() / 1000
    if (info.expira_em <= agora || info.limite_absoluto_em <= agora) {
      expirar()
      return
    }
    agendar((Math.min(info.renovar_em, info.expira_em) - agora) * 1000)
  }
  async function executar() {
    try {
      const info = await cliente.get('/api/sessao/status')
      if (!ativo || encerrado) return
      if (info.renovar_em > Date.now() / 1000) { agendarPrazos(info); return }
      const renovou = await exclusivo(async () => {
        const atualizado = await cliente.get('/api/sessao/status')
        if (!ativo || encerrado || atualizado.renovar_em > Date.now() / 1000) return false
        await cliente.post('/api/sessao/renovar')
        return true
      })
      if (!ativo || encerrado) return
      if (renovou) sinalizar('renovada')
      agendarPrazos(await cliente.get('/api/sessao/status'))
    } catch (erro) {
      if (!ativo || encerrado) return
      if (erro.status === 401) {
        // Outra aba pode ter rotacionado o cookie enquanto esta requisição estava no ar.
        try {
          const info = await cliente.get('/api/sessao/status')
          if (!ativo || encerrado) return
          agendarPrazos(info)
          return
        } catch (segundoErro) {
          if (segundoErro.status === 401) { expirar(); return }
        }
      }
      // Erros de rede e 403 não devem produzir logout nem loop de requisições.
      agendar(RETENTAR)
    }
  }
  function verificar() {
    if (!ativo || encerrado) return Promise.resolve()
    if (pendente) return pendente
    const atual = executar()
    pendente = atual
    void atual.finally(() => { if (pendente === atual) pendente = null })
    return atual
  }
  function iniciar() {
    if (ativo || encerrado) return
    ativo = true
    janela.addEventListener?.('online', verificar)
    janela.addEventListener?.('storage', receberStorage)
    documento?.addEventListener?.('visibilitychange', aoVisivel)
    if (canal) canal.onmessage = (e) => receber(e.data)
    void verificar()
  }
  function avisarSaida() {
    sinalizar('sair')
    expirar()
  }
  return { iniciar, parar, verificar, avisarSaida }
}
