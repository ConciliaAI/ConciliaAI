import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import Icone from './Icone'

// Sino do topo: lista o que precisa de atenção (app/notificacoes.py) e avisa pelo navegador quando
// aparece nota com problema nova. Atualiza sozinho a cada 30 segundos.
const COR = {
  critica: 'bg-erro', alta: 'bg-erro', media: 'bg-ambar', baixa: 'bg-confere', info: 'bg-suave',
}
const ROTULO = { critica: 'Crítica', alta: 'Alta', media: 'Média', baixa: 'Baixa', info: 'Aviso' }

function quando(t) {
  if (!t) return ''
  const [d, h] = t.split(' ')
  const [a, m, dia] = d.split('-')
  return `${dia}/${m}/${a.slice(2)} ${(h || '').slice(0, 5)}`
}

export default function SinoNotificacoes({ ws }) {
  const [dados, setDados] = useState(null)
  const [aberto, setAberto] = useState(false)
  const [permissao, setPermissao] = useState(() => (typeof Notification === 'undefined' ? 'indisponivel' : Notification.permission))
  const anterior = useRef(null)
  const caixa = useRef(null)

  const atualizar = useCallback(async () => {
    if (!ws) return
    try {
      const d = await api.get(`/api/ws/${ws}/notificacoes`)
      setDados(d)
      const antes = anterior.current
      anterior.current = d.notas_com_problema
      if (antes !== null && d.notas_com_problema > antes && typeof Notification !== 'undefined'
          && Notification.permission === 'granted') {
        const novas = d.notas_com_problema - antes
        const primeira = d.itens.find((i) => i.tipo === 'nota')
        new Notification(`Concilia AI: ${novas} nota(s) com problema`, { body: primeira?.titulo || 'Veja na Revisão humana.', tag: 'concilia-notas' })
      }
    } catch { /* o sino fica com o último valor */ }
  }, [ws])

  useEffect(() => {
    anterior.current = null
    atualizar()
    const t = setInterval(atualizar, 30000)
    return () => clearInterval(t)
  }, [atualizar])

  useEffect(() => {
    if (!aberto) return
    const fora = (e) => { if (caixa.current && !caixa.current.contains(e.target)) setAberto(false) }
    const esc = (e) => { if (e.key === 'Escape') setAberto(false) }
    const trocou = () => setAberto(false)
    document.addEventListener('mousedown', fora)
    document.addEventListener('keydown', esc)
    window.addEventListener('hashchange', trocou)
    return () => {
      document.removeEventListener('mousedown', fora)
      document.removeEventListener('keydown', esc)
      window.removeEventListener('hashchange', trocou)
    }
  }, [aberto])

  async function ativarAvisos() {
    if (typeof Notification === 'undefined') return
    setPermissao(await Notification.requestPermission())
  }

  const total = dados?.total || 0
  const urgentes = dados?.itens?.filter((i) => i.severidade === 'critica' || i.severidade === 'alta').length || 0
  return (
    <div className="relative" ref={caixa}>
      <button onClick={() => { setAberto((v) => !v); if (!aberto) atualizar() }}
              className="relative grid size-12 place-items-center rounded-full border border-borda text-noite hover:bg-papel"
              aria-label={total > 0 ? `Notificações: ${total}` : 'Notificações'} aria-expanded={aberto}>
        <Icone nome="sino" className="size-5" />
        {total > 0 && (
          <span className={`absolute -top-0.5 -right-0.5 grid h-5 min-w-5 place-items-center rounded-full px-1 text-[0.6875rem] font-bold text-white ring-2 ring-white ${urgentes ? 'bg-erro' : 'bg-confere'}`}>
            {total > 99 ? '99+' : total}
          </span>
        )}
      </button>
      {aberto && (
        <div className="fixed inset-x-3 top-20 z-50 grid max-h-[75vh] grid-rows-[auto_1fr_auto] overflow-hidden rounded-3xl border border-borda bg-white shadow-xl sm:absolute sm:inset-x-auto sm:top-14 sm:right-0 sm:w-[24rem]"
             role="dialog" aria-label="Notificações">
          <div className="flex items-center justify-between gap-3 border-b border-borda px-5 py-4">
            <div>
              <b className="text-base">Notificações</b>
              <p className="text-xs text-apoio">{total ? `${total} item(ns) pedindo atenção` : 'Nada pendente'}</p>
            </div>
            <button onClick={() => setAberto(false)} className="rounded-full p-2 text-apoio hover:bg-papel" aria-label="Fechar">
              <Icone nome="fechar" className="size-4" />
            </button>
          </div>
          <ul className="overflow-y-auto">
            {!dados && <li className="px-5 py-6 text-sm text-apoio">Carregando…</li>}
            {dados && !total && <li className="px-5 py-8 text-center text-sm text-apoio">Tudo em dia: nenhuma nota com problema.</li>}
            {dados?.itens?.map((i) => (
              <li key={i.id} className="border-b border-borda last:border-b-0">
                <a href={i.link} onClick={() => setAberto(false)} className="flex gap-3 px-5 py-3.5 hover:bg-papel">
                  <span className={`mt-1.5 size-2.5 shrink-0 rounded-full ${COR[i.severidade] || 'bg-suave'}`} aria-hidden />
                  <span className="min-w-0">
                    <span className="block text-sm font-bold">{i.titulo}</span>
                    {i.mensagem && <span className="line-clamp-2 block text-xs text-apoio">{i.mensagem}</span>}
                    <span className="mt-0.5 block text-[0.6875rem] text-suave">
                      {ROTULO[i.severidade] || i.severidade}{i.quando ? ` · ${quando(i.quando)}` : ''}
                    </span>
                  </span>
                </a>
              </li>
            ))}
          </ul>
          <div className="grid gap-1 border-t border-borda bg-papel px-5 py-3 text-xs text-apoio">
            {permissao === 'default' && (
              <button onClick={ativarAvisos} className="justify-self-start font-bold text-confere hover:underline">
                Avisar neste navegador quando chegar nota com problema
              </button>
            )}
            {permissao === 'granted' && <span>Avisos do navegador ligados.</span>}
            {permissao === 'denied' && <span>Avisos do navegador bloqueados nas permissões do site.</span>}
            {dados?.externo?.length > 0 && <span>Também avisa por {dados.externo.join(' e ')}.</span>}
          </div>
        </div>
      )}
    </div>
  )
}
