import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { assistantStatus, correctProperty, listProperties } from './api'
import Chat from './Chat'
import ImportPanel from './ImportPanel'
import MapView from './MapView'
import PropertyList from './PropertyList'
import { formatDateTime, plural } from './format'
import { IconLayers } from './icons'
import './App.css'

const STATUS_INTERVAL_MS = 30000

function Counters({ summary }) {
  if (!summary) return <span>Nenhuma base importada</span>
  return (
    <>
      <span>{plural(summary.imoveis, 'imóvel', 'imóveis')}</span>
      <span aria-hidden="true">·</span>
      <span>{plural(summary.poligonos, 'polígono', 'polígonos')}</span>
      <span aria-hidden="true">·</span>
      <span className={summary.pendencias_cadastrais ? 'contador-erro' : undefined}>
        {plural(summary.pendencias_cadastrais, 'pendência cadastral', 'pendências cadastrais')}
      </span>
      <span aria-hidden="true">·</span>
      <span className={summary.alertas_mapa ? 'contador-alerta' : undefined}>
        {plural(summary.alertas_mapa, 'alerta de mapa', 'alertas de mapa')}
      </span>
    </>
  )
}

export default function App() {
  const [session, setSession] = useState(null) // importação atual: { id, criada_em, arquivos, lotes }
  const [properties, setProperties] = useState([])
  const [summary, setSummary] = useState(null)
  const [selectedKey, setSelectedKey] = useState(null)
  const [focus, setFocus] = useState(null) // pedido da lista para enquadrar um lote
  const [assistant, setAssistant] = useState({ disponivel: null, modelo: '', detalhe: '' })
  const focusSeq = useRef(0)

  const checkAssistant = useCallback(() => {
    assistantStatus()
      .then(setAssistant)
      .catch((e) => setAssistant({ disponivel: false, modelo: '', detalhe: e.message }))
  }, [])

  useEffect(() => {
    checkAssistant()
    const id = setInterval(checkAssistant, STATUS_INTERVAL_MS)
    return () => clearInterval(id)
  }, [checkAssistant])

  const byKey = useMemo(() => new Map(properties.map((p) => [p.chave, p])), [properties])
  const byLot = useMemo(() => {
    const groups = new Map()
    for (const p of properties) {
      if (!p.geolot) continue
      if (!groups.has(p.geolot)) groups.set(p.geolot, [])
      groups.get(p.geolot).push(p)
    }
    return groups
  }, [properties])

  const selected = selectedKey ? (byKey.get(selectedKey) ?? null) : null
  const lotMates = selected ? (byLot.get(selected.geolot) ?? [selected]) : []

  // A importação devolve resumo e lotes; a lista vem da rota de consulta.
  async function handleImported(result) {
    const list = await listProperties(result.id)
    setSession(result)
    setProperties(list.imoveis)
    setSummary(list.resumo)
    setSelectedKey(null)
    setFocus(null)
  }

  function selectFromList(key) {
    const property = byKey.get(key)
    setSelectedKey(key)
    focusSeq.current += 1
    setFocus(property?.tem_poligono ? { geolot: property.geolot, seq: focusSeq.current } : null)
  }

  function selectLot(geolot) {
    const mates = byLot.get(geolot) ?? []
    if (!mates.length) return
    const current = mates.find((p) => p.chave === selectedKey)
    setSelectedKey((current ?? mates.find((p) => p.status !== 'ok') ?? mates[0]).chave)
  }

  async function confirmCorrection(key, campo, valor) {
    const result = await correctProperty(session.id, key, campo, valor)
    setProperties((prev) => prev.map((p) => (p.chave === key ? result.imovel : p)))
    setSummary(result.resumo)
    return result
  }

  return (
    <div className="app">
      <header className="topo">
        <div className="topo-marca">
          <IconLayers size={26} />
          <h1>Pré-validador Sinter</h1>
        </div>
        <p className="topo-info">
          {session ? (
            <>
              <span>
                {session.arquivos.imoveis} · {session.arquivos.lotes}
              </span>
              <span className="topo-separador" aria-hidden="true" />
              <span>Importado em {formatDateTime(session.criada_em)}</span>
            </>
          ) : (
            <span>Nenhuma base importada</span>
          )}
        </p>
      </header>

      <main className="area">
        <aside className="coluna coluna-esquerda" aria-label="Importação e imóveis">
          <ImportPanel onImported={handleImported} />
          <PropertyList
            key={session?.id ?? 'vazio'}
            properties={properties}
            total={summary?.imoveis}
            selectedKey={selectedKey}
            onSelect={selectFromList}
          />
        </aside>

        <section className="coluna coluna-mapa" aria-labelledby="titulo-mapa">
          <div className="mapa-cabecalho">
            <h2 id="titulo-mapa" className="secao-titulo">
              Mapa cadastral
            </h2>
            {summary && <span className="tag">{plural(summary.poligonos, 'lote', 'lotes')}</span>}
          </div>
          <MapView
            lots={session?.lotes}
            byLot={byLot}
            selected={selected}
            focus={focus}
            onSelectLot={selectLot}
          />
          <footer className="mapa-rodape" aria-live="polite">
            <Counters summary={summary} />
          </footer>
        </section>

        <aside className="coluna coluna-direita" aria-label="Assistente de revisão">
          <Chat
            importId={session?.id}
            property={selected}
            lotMates={lotMates}
            onChoose={setSelectedKey}
            onConfirm={confirmCorrection}
            assistant={assistant}
            onCheckAssistant={checkAssistant}
          />
        </aside>
      </main>
    </div>
  )
}
