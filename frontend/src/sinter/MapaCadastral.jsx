import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AttributionControl,
  CircleMarker,
  MapContainer,
  Marker,
  Polygon,
  TileLayer,
  Tooltip,
  useMapEvents,
} from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { plural, rotuloImovel } from '../format'
import { IconExtent, IconMinus, IconNoGeometry, IconPlus } from '../icons'

const CENTRO_INICIAL = [-26.25, -49.38] // São Bento do Sul (SC)
const AJUSTE = { padding: [32, 32] }
// Com a base inteira na tela, os lotes têm poucos pixels. Até este zoom, cada lote
// ganha também um ponto clicável dentro do polígono.
const ZOOM_MAX_PONTO = 16

const ESTILO_LOTE = {
  passou: { color: '#5C5CFF', weight: 1, opacity: 0.8, fillColor: '#5C5CFF', fillOpacity: 0.18 },
  pendente: { color: '#9B1C1C', weight: 1.5, opacity: 1, fillColor: '#E5484D', fillOpacity: 0.55 },
  alerta: { color: '#8A4B00', weight: 1.5, opacity: 1, fillColor: '#F28C28', fillOpacity: 0.5 },
  sem_cadastro: {
    color: '#9FA3B9',
    weight: 1,
    opacity: 0.8,
    fillColor: '#9FA3B9',
    fillOpacity: 0.12,
    dashArray: '4 3',
  },
}
const ESTILO_SELECIONADO = { color: '#181A29', weight: 3, opacity: 1 }
const ESTILO_PONTO = { color: '#5C5CFF', weight: 1, fillColor: '#5C5CFF', fillOpacity: 0.55 }
const ESTILO_PONTO_SELECIONADO = { color: '#181A29', weight: 2.5, fillColor: '#5C5CFF', fillOpacity: 0.9 }

const icone = (classe, texto, selecionado) =>
  L.divIcon({
    className: `marcador-lote ${classe}${selecionado ? ' selecionado' : ''}`,
    html: `<span aria-hidden="true">${texto}</span>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  })
const ICONES = {
  pendente: [icone('pendente', '!', false), icone('pendente', '!', true)],
  alerta: [icone('alerta', '!', false), icone('alerta', '!', true)],
}

const paraLatLngs = (g) => L.GeoJSON.coordsToLatLngs(g.coordinates, g.type === 'MultiPolygon' ? 2 : 1)

function TextoTooltip({ unidades, selecionado, geolot }) {
  if (!unidades.length) {
    return (
      <>
        <strong>{geolot}</strong>
        <span>Lote sem imóvel nesta importação</span>
      </>
    )
  }
  const principal = selecionado ?? unidades.find((i) => i.status !== 'passou') ?? unidades[0]
  return (
    <>
      <strong>{rotuloImovel(principal)}</strong>
      <span>{principal.resumo}</span>
      {unidades.length > 1 && <span className="tooltip-extra">{unidades.length} inscrições neste lote</span>}
    </>
  )
}

// Painel de números do guia visual: prontos (passaram), em revisão (só alerta de
// mapa) e impedem o CIB (alguma pendência de severidade erro).
function Numeros({ c }) {
  if (!c?.imoveis) return null
  const pct = Math.round((c.status_passou / c.imoveis) * 100)
  return (
    <div className="sinter-numeros">
      <div className="sinter-numero ok">
        <strong>{pct}%</strong>
        <span>prontos ({plural(c.status_passou, 'imóvel', 'imóveis')})</span>
      </div>
      <div className="sinter-numero alerta">
        <strong>{c.status_alerta}</strong>
        <span>em revisão de mapa</span>
      </div>
      <div className="sinter-numero erro">
        <strong>{c.status_pendente}</strong>
        <span>impedem o CIB</span>
      </div>
    </div>
  )
}

function ObservarZoom({ onZoom }) {
  const map = useMapEvents({ zoomend: () => onZoom(map.getZoom()) })
  return null
}

function Contadores({ c }) {
  if (!c) return <span>Nenhuma importação carregada</span>
  return (
    <>
      <span>{plural(c.imoveis, 'imóvel', 'imóveis')}</span>
      <span aria-hidden="true">·</span>
      <span className={c.pendencias_cadastrais ? 'contador-erro' : undefined}>
        {plural(c.pendencias_cadastrais, 'pendência cadastral', 'pendências cadastrais')}
      </span>
      <span aria-hidden="true">·</span>
      <span className={c.alertas_mapa ? 'contador-alerta' : undefined}>
        {plural(c.alertas_mapa, 'alerta de mapa', 'alertas de mapa')}
      </span>
      {c.avisos > 0 && (
        <>
          <span aria-hidden="true">·</span>
          <span>{plural(c.avisos, 'aviso', 'avisos')}</span>
        </>
      )}
    </>
  )
}

export default function MapaCadastral({ dados, porLote, selecionado, foco, ativo, onSelecionarLote }) {
  const [map, setMap] = useState(null)
  const [zoom, setZoom] = useState(13)
  const camadas = useRef(new Map())
  const ultimaExtensao = useRef('')

  const formas = useMemo(
    () =>
      (dados?.mapa?.features ?? [])
        .filter((f) => f.geometry)
        .map((f) => {
          const latlngs = paraLatLngs(f.geometry)
          const limites = L.latLngBounds(latlngs.flat(3))
          const geolot = f.properties.geolot
          // Ponto interno calculado no backend (representative_point); sem imóvel, o centro da caixa.
          const centro = (porLote.get(geolot) ?? []).find((i) => i.mapa?.centro)?.mapa.centro
          return {
            geolot,
            status: f.properties.status,
            latlngs,
            limites,
            ponto: centro ? [centro[1], centro[0]] : limites.getCenter(),
          }
        }),
    [dados, porLote],
  )
  const formaPorLote = useMemo(() => new Map(formas.map((f) => [f.geolot, f])), [formas])
  const extensao = useMemo(() => {
    const e = dados?.extensao
    return e ? L.latLngBounds([e[1], e[0]], [e[3], e[2]]) : null
  }, [dados])

  // O mapa fica numa aba escondida: recalcula o tamanho quando ela aparece e
  // enquadra a base uma vez por importação.
  useEffect(() => {
    if (!map || !ativo) return
    map.invalidateSize()
    const chave = dados?.importacao?.id ?? ''
    if (extensao?.isValid() && chave !== ultimaExtensao.current) {
      ultimaExtensao.current = chave
      map.fitBounds(extensao, AJUSTE)
    }
  }, [map, ativo, extensao, dados])

  // Seleção feita na lista: voa até o lote. Sem polígono, o mapa fica onde está.
  useEffect(() => {
    const forma = foco && formaPorLote.get(foco.geolot)
    if (map && ativo && forma) map.flyToBounds(forma.limites, { padding: [80, 80], maxZoom: 18, duration: 0.6 })
  }, [map, ativo, foco, formaPorLote])

  const loteSelecionado = selecionado?.mapa?.tem_geometria ? selecionado.geolot : null
  useEffect(() => {
    if (loteSelecionado) camadas.current.get(loteSelecionado)?.bringToFront()
  }, [loteSelecionado, formas])

  return (
    <section className="panel sinter-mapa" aria-labelledby="titulo-mapa">
      <header className="panel-header">
        <h2 id="titulo-mapa">Mapa cadastral</h2>
        {dados && <span className="contador">{plural(formas.length, 'lote', 'lotes')}</span>}
      </header>
      <Numeros c={dados?.contadores} />
      <div className="sinter-canvas">
        <MapContainer
          ref={setMap}
          center={CENTRO_INICIAL}
          zoom={13}
          zoomControl={false}
          attributionControl={false}
          scrollWheelZoom
          className="sinter-leaflet"
        >
          <TileLayer
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            maxZoom={19}
          />
          <AttributionControl position="bottomright" prefix={false} />
          <ObservarZoom onZoom={setZoom} />
          {formas.map((f) => {
            const unidades = porLote.get(f.geolot) ?? []
            const ativoLote = f.geolot === loteSelecionado
            const estilo = ESTILO_LOTE[f.status] ?? ESTILO_LOTE.sem_cadastro
            return (
              <Polygon
                key={`${f.geolot}-${f.status}`}
                positions={f.latlngs}
                pathOptions={ativoLote ? { ...estilo, ...ESTILO_SELECIONADO } : estilo}
                ref={(camada) => {
                  if (camada) camadas.current.set(f.geolot, camada)
                  else camadas.current.delete(f.geolot)
                }}
                eventHandlers={{ click: () => onSelecionarLote(f.geolot) }}
              >
                {ativoLote ? (
                  // Deslocado para cima para não cobrir o marcador "!" do lote.
                  <Tooltip key="selecionado" permanent direction="top" offset={[0, -18]} className="tooltip-lote">
                    <TextoTooltip unidades={unidades} selecionado={selecionado} geolot={f.geolot} />
                  </Tooltip>
                ) : (
                  <Tooltip key="passagem" sticky direction="top" className="tooltip-lote">
                    <TextoTooltip unidades={unidades} geolot={f.geolot} />
                  </Tooltip>
                )}
              </Polygon>
            )
          })}
          {formas.map((f) => {
            const ativoLote = f.geolot === loteSelecionado
            const clique = { click: () => onSelecionarLote(f.geolot) }
            const par = ICONES[f.status]
            if (par) {
              const titulo = (porLote.get(f.geolot) ?? []).map(rotuloImovel).join(', ')
              return (
                <Marker
                  key={`marcador-${f.geolot}-${f.status}`}
                  position={f.ponto}
                  icon={par[ativoLote ? 1 : 0]}
                  title={titulo}
                  alt={`Lote com ${f.status === 'pendente' ? 'pendência' : 'alerta'}: ${titulo}`}
                  zIndexOffset={ativoLote ? 1000 : 0}
                  eventHandlers={clique}
                />
              )
            }
            if (zoom >= ZOOM_MAX_PONTO) return null
            return (
              <CircleMarker
                key={`ponto-${f.geolot}`}
                center={f.ponto}
                radius={ativoLote ? 7 : 4}
                pathOptions={ativoLote ? ESTILO_PONTO_SELECIONADO : ESTILO_PONTO}
                eventHandlers={clique}
              />
            )
          })}
        </MapContainer>

        <div className="mapa-controles">
          <div className="mapa-controles-grupo">
            <button type="button" aria-label="Aproximar" title="Aproximar" onClick={() => map?.zoomIn()}>
              <IconPlus size={18} />
            </button>
            <button type="button" aria-label="Afastar" title="Afastar" onClick={() => map?.zoomOut()}>
              <IconMinus size={18} />
            </button>
          </div>
          <div className="mapa-controles-grupo">
            <button
              type="button"
              aria-label="Voltar à extensão da base"
              title="Voltar à extensão da base"
              disabled={!extensao?.isValid()}
              onClick={() => map?.fitBounds(extensao, AJUSTE)}
            >
              <IconExtent size={18} />
            </button>
          </div>
        </div>

        {!dados && <p className="mapa-vazio">Importe o cadastro e os lotes para ver o mapa.</p>}
        {selecionado && !selecionado.mapa?.tem_geometria && (
          <p className="mapa-aviso" role="status">
            <IconNoGeometry size={18} />
            <span>
              <strong>{rotuloImovel(selecionado)}</strong>: lote sem geometria. O imóvel não aparece no mapa.
            </span>
          </p>
        )}
      </div>
      <footer className="sinter-rodape" aria-live="polite">
        <span className="sinter-contadores">
          <Contadores c={dados?.contadores} />
        </span>
        <span className="sinter-legenda">
          {[
            ['passou', 'Pronto'],
            ['alerta', 'Revisão de mapa'],
            ['pendente', 'Impede o CIB'],
          ].map(([s, r]) => (
            <span key={s}>
              <i style={{ background: ESTILO_LOTE[s].fillColor }} /> {r}
            </span>
          ))}
        </span>
      </footer>
    </section>
  )
}
