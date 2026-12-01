import { useState } from 'react'
import { api } from '../api'

// Pede o motivo e só então busca o original. O conteúdo fica só nesta tela: nada é guardado no navegador.
export default function VerOriginal({ url, aoAbrir }) {
  const [pedindo, setPedindo] = useState(false)
  const [motivo, setMotivo] = useState('')
  const [erro, setErro] = useState('')
  const [enviando, setEnviando] = useState(false)

  async function abrir(e) {
    e.preventDefault()
    setErro('')
    setEnviando(true)
    try {
      const original = await api.post(url, { motivo })
      setPedindo(false)
      setMotivo('')
      aoAbrir(original)
    } catch (falha) {
      setErro(falha.message)
    } finally {
      setEnviando(false)
    }
  }

  if (!pedindo) {
    return (
      <button type="button" onClick={() => setPedindo(true)}
              className="h-11 justify-self-start rounded-full border-2 border-confere px-6 text-sm font-bold text-tinta hover:bg-nevoa">
        Ver original
      </button>
    )
  }
  return (
    <form onSubmit={abrir} className="grid gap-3 rounded-2xl border border-borda p-5">
      <label className="grid gap-1 text-sm font-semibold">
        Por que você precisa ver o original?
        <input value={motivo} onChange={(e) => setMotivo(e.target.value)} minLength={5} maxLength={500} required autoFocus
               className="rounded-xl border border-borda bg-white px-4 py-2 font-normal" />
      </label>
      <p className="text-xs text-apoio">Seu usuário, o horário e o motivo ficam registrados. Não escreva dados pessoais no motivo.</p>
      {erro && <p role="alert" className="text-sm text-erro">{erro}</p>}
      <div className="flex gap-3">
        <button type="submit" disabled={enviando || motivo.trim().length < 5}
                className="h-11 rounded-full bg-confere px-6 text-sm font-bold text-white disabled:opacity-40">
          {enviando ? 'Abrindo…' : 'Registrar e abrir'}
        </button>
        <button type="button" onClick={() => setPedindo(false)} className="h-11 px-4 text-sm font-bold text-tinta hover:underline">Cancelar</button>
      </div>
    </form>
  )
}
