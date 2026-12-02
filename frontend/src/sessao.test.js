import test from 'node:test'
import assert from 'node:assert/strict'
import { criarGerenciadorSessao } from './sessao.js'

const H = 3600
function contexto() {
  const timers = new Map()
  const listeners = new Map()
  const storage = new Map()
  let tempo = 0
  let id = 0
  const janela = {
    localStorage: {
      getItem(k) { return storage.get(k) ?? null },
      setItem(k, v) { storage.set(k, v) },
      removeItem(k) { storage.delete(k) },
    },
    navigator: {},
    addEventListener(tipo, fn) { listeners.set(tipo, fn) },
    removeEventListener(tipo) { listeners.delete(tipo) },
    setTimeout(fn, ms) { const n = ++id; timers.set(n, { fn, ms }); return n },
    clearTimeout(n) { timers.delete(n) },
  }
  const document = { hidden: false,
    addEventListener(tipo, fn) { listeners.set(tipo, fn) },
    removeEventListener(tipo) { listeners.delete(tipo) },
  }
  const real = Date.now
  Date.now = () => tempo * H * 1000
  return { ambiente: { window: janela, document }, janela, timers, listeners,
    mudarHora(h) { tempo = h },
    hora() { return tempo },
    restaurar() { Date.now = real },
  }
}
function clienteFalso(ctx) {
  let emitido = 0
  let revogado = false
  let contagem = 0
  return {
    get renovacoes() { return contagem },
    revogar() { revogado = true },
    async get() {
      if (revogado || ctx.hora() >= 24 || ctx.hora() >= emitido + 12) throw { status: 401 }
      return { expira_em: Math.min(emitido + 12, 24) * H,
        renovar_em: (emitido + 10) * H, limite_absoluto_em: 24 * H }
    },
    async post() {
      if (revogado || ctx.hora() >= 24 || ctx.hora() >= emitido + 12) throw { status: 401 }
      contagem += 1
      emitido = ctx.hora()
      return { ok: true }
    },
  }
}

test('não renova antes de 10 horas, renova ao completar 10 horas', async () => {
  const ctx = contexto()
  try {
    const cliente = clienteFalso(ctx)
    const g = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente })
    g.iniciar(); await g.verificar()
    assert.equal(cliente.renovacoes, 0)
    ctx.mudarHora(10)
    await g.verificar()
    assert.equal(cliente.renovacoes, 1)
    g.parar()
  } finally { ctx.restaurar() }
})

test('duas abas usam Web Locks e não duplicam rotação', async () => {
  const ctx = contexto()
  try {
    ctx.mudarHora(10)
    const cliente = clienteFalso(ctx)
    let fila = Promise.resolve()
    ctx.janela.navigator.locks = { request(_nome, _opcoes, callback) {
      const exec = fila.then(callback)
      fila = exec.catch(() => {})
      return exec
    } }
    const a = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente })
    const b = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente })
    a.iniciar(); b.iniciar()
    await Promise.all([a.verificar(), b.verificar()])
    assert.equal(cliente.renovacoes, 1)
    a.parar(); b.parar()
  } finally { ctx.restaurar() }
})

test('revogação e limite absoluto encerram a sessão', async () => {
  const ctx = contexto()
  try {
    const cliente = clienteFalso(ctx)
    let expira = 0
    const g = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente,
      aoExpirar: () => { expira += 1 } })
    g.iniciar(); await g.verificar()
    cliente.revogar()
    await g.verificar()
    assert.equal(expira, 1)
    g.parar()

    ctx.mudarHora(24)
    const novo = clienteFalso(ctx)
    const g2 = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente: novo,
      aoExpirar: () => { expira += 1 } })
    g2.iniciar(); await g2.verificar()
    assert.equal(expira, 2)
    g2.parar()
  } finally { ctx.restaurar() }
})

test('logout encerra o agendador e impede novas renovações', async () => {
  const ctx = contexto()
  try {
    const cliente = clienteFalso(ctx)
    let expira = 0
    const g = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente,
      aoExpirar: () => { expira += 1 } })
    g.iniciar(); await g.verificar()
    g.avisarSaida()
    ctx.mudarHora(10)
    await g.verificar()
    assert.equal(cliente.renovacoes, 0)
    assert.equal(expira, 1)
    assert.equal(ctx.timers.size, 0)
  } finally { ctx.restaurar() }
})

test('falha temporária não produz loop nem logout automático', async () => {
  const ctx = contexto()
  try {
    let chamadas = 0
    let expira = 0
    const cliente = { async get() { chamadas += 1; throw Error('rede indisponível') } }
    const g = criarGerenciadorSessao({ ambiente: ctx.ambiente, cliente,
      aoExpirar: () => { expira += 1 } })
    g.iniciar(); await g.verificar()
    assert.equal(chamadas, 1)
    assert.equal(expira, 0)
    assert.equal(ctx.timers.size, 1)
    g.parar()
  } finally { ctx.restaurar() }
})

test('logout recebido de outra aba interrompe o gerenciador', async () => {
  const ctx = contexto()
  try {
    let saiu = 0
    const g = criarGerenciadorSessao({
      ambiente: ctx.ambiente, cliente: clienteFalso(ctx),
      aoExpirar: () => { saiu += 1 },
    })
    g.iniciar(); await g.verificar()
    const storage = ctx.listeners.get('storage')
    storage({ key: 'concilia:sessao:sinal',
      newValue: JSON.stringify({ tipo: 'sair', id: 'outra-aba' }) })
    assert.equal(saiu, 1)
    assert.equal(ctx.timers.size, 0)
  } finally { ctx.restaurar() }
})
