import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { listModels, listarImoveis, statusAssistente } from './api'
import { formatarDataHora } from './format'
import AssistenteRevisao from './sinter/AssistenteRevisao'
import ImportacaoPanel from './sinter/ImportacaoPanel'
import ListaImoveis from './sinter/ListaImoveis'
import MapaCadastral from './sinter/MapaCadastral'
import './SinterView.css'

const CHAVE_IMPORTACAO = 'sinter-importacao'
const INTERVALO_STATUS_MS = 30000

export default function SinterView({ ativo, onInfo }) {
  const [importacaoId, setImportacaoId] = useState(() => localStorage.getItem(CHAVE_IMPORTACAO))
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [selecionado, setSelecionado] = useState(null)
  const [foco, setFoco] = useState(null) // pedido da lista para enquadrar um lote
  const [status, setStatus] = useState({ online: null, modelo: '' })
  const seqFoco = useRef(0)

  const carregar = useCallback(async (id) => {
    try {
      setDados(await listarImoveis(id))
      setErro('')
    } catch (e) {
      setDados(null)
      if (/não encontrada/i.test(e.message)) {
        // A importação guardada no navegador foi apagada do banco: volta ao estado vazio.
        localStorage.removeItem(CHAVE_IMPORTACAO)
        setImportacaoId(null)
        setErro('')
      } else {
        setErro(`Não foi possível carregar a importação: ${e.message}`)
      }
    }
  }, [])

  useEffect(() => {
    if (importacaoId) carregar(importacaoId)
  }, [importacaoId, carregar])

  const verificar = useCallback(() => {
    statusAssistente()
      .then((r) => setStatus((s) => ({ ...s, online: Boolean(r?.online) })))
      .catch(() => setStatus((s) => ({ ...s, online: false })))
  }, [])

  // Status do Ollama a cada 30 s enquanto a aba está aberta; o nome do modelo
  // vem do /api/models (o padrão é o primeiro).
  useEffect(() => {
    if (!ativo) return
    verificar()
    listModels()
      .then((m) => setStatus((s) => ({ ...s, modelo: m?.[0]?.name ?? '' })))
      .catch(() => {})
    const id = setInterval(verificar, INTERVALO_STATUS_MS)
    return () => clearInterval(id)
  }, [ativo, verificar])

  // Linha do cabeçalho escuro: regras usadas, dados e data da importação.
  const imp = dados?.importacao
  useEffect(() => {
    onInfo?.(
      imp
        ? `Regras: ${imp.regras} · Dados: ${imp.municipio || 'cadastro municipal'} (${imp.arquivo_cadastro}) · ` +
            `importado em ${formatarDataHora(imp.criada_em)}`
        : '',
    )
  }, [imp, onInfo])

  const imoveis = useMemo(() => dados?.imoveis ?? [], [dados])
  const porId = useMemo(() => new Map(imoveis.map((i) => [i.identificador, i])), [imoveis])
  const porLote = useMemo(() => {
    const grupos = new Map()
    for (const i of imoveis) {
      if (!i.geolot) continue
      if (!grupos.has(i.geolot)) grupos.set(i.geolot, [])
      grupos.get(i.geolot).push(i)
    }
    return grupos
  }, [imoveis])
  const imovel = selecionado ? (porId.get(selecionado) ?? null) : null
  const unidades = imovel ? (porLote.get(imovel.geolot) ?? [imovel]) : []

  async function aoImportar(r) {
    localStorage.setItem(CHAVE_IMPORTACAO, r.id)
    setSelecionado(null)
    setFoco(null)
    setImportacaoId(r.id)
    if (r.id === importacaoId) await carregar(r.id)
  }

  function selecionarDaLista(id) {
    const i = porId.get(id)
    setSelecionado(id)
    seqFoco.current += 1
    setFoco(i?.mapa?.tem_geometria ? { geolot: i.geolot, seq: seqFoco.current } : null)
  }

  function selecionarLote(geolot) {
    const lote = porLote.get(geolot) ?? []
    if (!lote.length) return
    const atual = lote.find((i) => i.identificador === selecionado)
    setSelecionado((atual ?? lote.find((i) => i.status !== 'passou') ?? lote[0]).identificador)
  }

  return (
    <div className="sinter">
      <aside className="sinter-col" aria-label="Importação e imóveis">
        <ImportacaoPanel importacao={dados?.importacao} onImportado={aoImportar} />
        <ListaImoveis
          key={dados?.importacao?.id ?? 'vazio'}
          imoveis={imoveis}
          contadores={dados?.contadores}
          selecionado={selecionado}
          onSelecionar={selecionarDaLista}
        />
      </aside>

      <MapaCadastral
        dados={dados}
        porLote={porLote}
        selecionado={imovel}
        foco={foco}
        ativo={ativo}
        onSelecionarLote={selecionarLote}
      />

      <AssistenteRevisao
        importacaoId={importacaoId}
        imovel={imovel}
        unidades={unidades}
        onEscolher={setSelecionado}
        onCorrigido={() => carregar(importacaoId)}
        status={status}
        onVerificar={verificar}
      />

      {erro && <p className="error sinter-erro">{erro}</p>}
    </div>
  )
}
