import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { criarGerenciadorSessao } from './sessao'
import BarraTopo from './components/BarraTopo'
import MenuLateral from './components/MenuLateral'
import Ajuda from './pages/Ajuda'
import Busca from './pages/Busca'
import Configuracoes from './pages/Configuracoes'
import Contratos from './pages/Contratos'
import Dashboard from './pages/Dashboard'
import Enviar from './pages/Enviar'
import Relatorios from './pages/Relatorios'
import Fiscais from './pages/Fiscais'
import Revisao from './pages/Revisao'
import Documento from './pages/Documento'
import Login from './pages/Login'
import NovoWorkspace from './pages/NovoWorkspace'

const CHAVE_WS = 'concilia.workspace' // último workspace aberto, por navegador

function lerWs() {
  try { return localStorage.getItem(CHAVE_WS) } catch { return null }
}

function rotaAtual() {
  return window.location.hash.replace('#', '').split('?')[0] || 'documentos'
}

export default function App() {
  const [estado, setEstado] = useState(null) // null = carregando
  const [rota, setRota] = useState(rotaAtual)
  const [contagens, setContagens] = useState(null)
  const [escolhido, setEscolhido] = useState(lerWs)
  const [menuAberto, setMenuAberto] = useState(false)
  const [busca, setBusca] = useState('')
  const gerenciadorSessao = useRef(null)

  const carregar = useCallback(async () => {
    try {
      setEstado(await api.get('/api/estado'))
    } catch {
      setEstado({ usuario: null, erro: true })
    }
  }, [])

  useEffect(() => { carregar() }, [carregar])
  // Acesso livre demonstrativo não possui cookie para renovar.
  useEffect(() => {
    if (!estado?.usuario || estado.acesso_livre) return undefined
    const gerenciador = criarGerenciadorSessao({
      aoExpirar: () => setEstado((anterior) => ({
        ...anterior, usuario: null, conta: null, clientes: [],
      })),
    })
    gerenciadorSessao.current = gerenciador
    gerenciador.iniciar()
    return () => {
      gerenciador.parar()
      if (gerenciadorSessao.current === gerenciador) gerenciadorSessao.current = null
    }
  }, [estado?.usuario?.usuario, estado?.acesso_livre]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const mudou = () => { setRota(rotaAtual()); setMenuAberto(false) }
    window.addEventListener('hashchange', mudou)
    return () => window.removeEventListener('hashchange', mudou)
  }, [])

  // Uma conta (a empresa) com vários workspaces (os clientes dela). Abre o último usado neste navegador.
  const clientes = estado?.clientes || []
  const ws = (clientes.find((w) => w.id === escolhido) || clientes[0])?.id
  const cliente = clientes.find((w) => w.id === ws)

  function trocarWorkspace(id) {
    setEscolhido(id)
    try { localStorage.setItem(CHAVE_WS, id) } catch { /* sem armazenamento: vale só nesta aba */ }
    setContagens(null)
    if (rota.startsWith('documento-') || rota.startsWith('fiscal-') || rota === 'busca' || rota === 'novo-workspace') {
      window.location.hash = 'documentos'
    }
  }

  async function workspaceCriado(id) {
    await carregar()
    trocarWorkspace(id)
    window.location.hash = 'documentos'
  }

  const atualizarContagens = useCallback(async () => {
    if (!ws) return
    try {
      const c = await api.get(`/api/ws/${ws}/contagens`)
      // Revisão humana = dúvidas da leitura + divergências abertas (a mesma fila da tela).
      setContagens({ ...c, revisao: (c.pendencias || 0) + (c.divergencias || 0) })
    } catch { /* o menu continua sem os números */ }
  }, [ws])
  useEffect(() => { atualizarContagens() }, [atualizarContagens, rota])
  // O plano conta os documentos da conta inteira: recarrega o estado ao trocar de tela.
  useEffect(() => { if (estado?.usuario) api.get('/api/estado').then(setEstado).catch(() => {}) }, [rota]) // eslint-disable-line react-hooks/exhaustive-deps

  async function sair() {
    try {
      await api.post('/api/sair')
    } catch (erro) {
      if (erro.status !== 401) {
        window.alert('Não foi possível encerrar a sessão. Verifique sua conexão e tente novamente.')
        return
      }
    }
    gerenciadorSessao.current?.avisarSaida()
    setEstado({ usuario: null })
  }

  if (!estado) return <div className="grid min-h-screen place-items-center text-apoio">Carregando…</div>
  if (estado.erro) {
    return (
      <div className="grid min-h-screen place-items-center px-4 text-center">
        <div className="grid gap-2">
          <h1 className="text-2xl font-extrabold">Não foi possível falar com o servidor</h1>
          <p className="text-apoio">Confira se a plataforma está rodando (uvicorn app.main:app --port 8000) e recarregue.</p>
        </div>
      </div>
    )
  }
  if (estado.usuario && window.location.hash.startsWith('#convite=')) {
    return (
      <div className="grid min-h-screen place-items-center p-6">
        <div className="grid max-w-md gap-4 rounded-2xl border border-borda p-8">
          <h1 className="text-2xl font-bold">Ativar convite</h1>
          <p className="text-apoio">Você está conectado como @{estado.usuario.usuario}. Saia desta conta antes de ativar o convite de outra pessoa.</p>
          <button className="rounded-xl bg-confere p-3 font-bold text-white" onClick={sair}>
            Sair e ativar convite
          </button>
        </div>
      </div>
    )
  }
  if (!estado.usuario) return <Login aoEntrar={carregar} cadastroAberto={estado.cadastro_aberto} />

  const perfil = estado.usuario.perfil
  let pagina
  if (rota === 'novo-workspace' || !ws) pagina = <NovoWorkspace primeiro={!ws} podeCriar={perfil === 'admin'} aoCriar={workspaceCriado} />
  else if (rota === 'documentos') pagina = <Dashboard ws={ws} perfil={estado.usuario.perfil} aoMudar={atualizarContagens} />
  else if (rota.startsWith('documento-')) pagina = <Documento key={rota} ws={ws} id={+rota.split('-')[1]} perfil={estado.usuario.perfil} aoMudar={atualizarContagens} />
  else if (rota === 'revisao') pagina = <Revisao ws={ws} perfil={estado.usuario.perfil} aoMudar={atualizarContagens} />
  else if (rota === 'enviar') pagina = <Enviar ws={ws} aoMudar={atualizarContagens} />
  else if (rota === 'busca') pagina = <Busca ws={ws} termo={busca} />
  else if (rota === 'contratos') pagina = <Contratos ws={ws} />
  else if (rota === 'relatorios') pagina = <Relatorios ws={ws} cliente={cliente?.nome} />
  else if (rota === 'fiscais') pagina = <Fiscais key="lista-fiscais" ws={ws} />
  else if (rota.startsWith('fiscal-')) pagina = <Fiscais key={rota} ws={ws} id={+rota.split('-')[1]} perfil={estado.usuario.perfil} />
  else if (rota === 'config') pagina = <Configuracoes key={window.location.hash} ws={ws} cliente={cliente} conta={estado.conta} usuario={estado.usuario} />
  else if (rota === 'ajuda') pagina = <Ajuda />
  else pagina = <Dashboard ws={ws} perfil={estado.usuario.perfil} aoMudar={atualizarContagens} />

  const menu = (
    <MenuLateral rota={rota.startsWith('documento-') ? 'documentos' : rota} contagens={contagens} totalDocumentos={estado.conta?.documentos}
                 limite={estado.conta?.limite_documentos} aoSair={estado.acesso_livre ? null : sair}
                 aoNavegar={() => setMenuAberto(false)} />
  )
  return (
    // Medidas do Figma (frame de 1440): margem 24, menu 248, espaço 24, barra do topo 72, espaço 20, painel com 32 de respiro.
    <div className="flex min-h-screen gap-6 p-3 sm:p-6">
      {/* Menu estático: rola junto com a página e ocupa a altura toda dela (o plano fica no fim). */}
      <div className="hidden min-h-[calc(100vh-3rem)] w-[15.5rem] shrink-0 lg:block">{menu}</div>
      {menuAberto && (
        <div className="fixed inset-0 z-40 bg-noite/40 p-3 lg:hidden" onClick={() => setMenuAberto(false)}>
          <div className="h-full w-fit rounded-[1.75rem] bg-noite" onClick={(e) => e.stopPropagation()}>{menu}</div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-5">
        <BarraTopo usuario={estado.usuario} clientes={clientes} ws={ws} aoTrocar={trocarWorkspace} aoAbrirMenu={() => setMenuAberto(true)}
                   aoBuscar={(t) => { setBusca(t); window.location.hash = 'busca' }} />
        {/* key={ws}: ao trocar de cliente, a tela recarrega do zero com os dados do novo workspace. */}
        <main key={ws} className="flex-1 rounded-[1.75rem] bg-white px-4 py-6 sm:px-8 sm:pt-[1.875rem] sm:pb-6">{pagina}</main>
      </div>
    </div>
  )
}
