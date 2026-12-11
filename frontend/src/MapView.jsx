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
import { propertyLabel } from './format'
import { IconExtent, IconMinus, IconNoGeometry, IconPlus } from './icons'

const BRAZIL_CENTER = [-14.235, -51.925]
const FIT_OPTIONS = { padding: [32, 32] }
// Na escala da base inteira os lotes têm poucos pixels. Até este zoom, cada lote
// também ganha um ponto clicável dentro do próprio polígono.
const DOT_MAX_ZOOM = 16

// Cores do guia visual: lote aprovado em lavanda discreta, pendência em vermelho.
const LOT_STYLE = {
  ok: { color: '#5C5CFF', weight: 1, opacity: 0.8, fillColor: '#5C5CFF', fillOpacity: 0.18 },
  pendente: { color: '#9B1C1C', weight: 1.5, opacity: 1, fillColor: '#E5484D', fillOpacity: 0.55 },
  semImovel: { color: '#9FA3B9', weight: 1, opacity: 0.8, fillColor: '#9FA3B9', fillOpacity: 0.12, dashArray: '4 3' },
}
const SELECTED_STYLE = { color: '#181A29', weight: 3, opacity: 1 }
const DOT_STYLE = { color: '#5C5CFF', weight: 1, fillColor: '#5C5CFF', fillOpacity: 0.55 }
const DOT_SELECTED_STYLE = { color: '#181A29', weight: 2.5, fillColor: '#5C5CFF', fillOpacity: 0.9 }

const pendingIcon = (selected) =>
  L.divIcon({
    className: `marcador-pendente${selected ? ' selecionado' : ''}`,
    html: '<span aria-hidden="true">!</span>',
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  })
const PENDING_ICON = pendingIcon(false)
const PENDING_ICON_SELECTED = pendingIcon(true)

const toLatLngs = (geometry) =>
  L.GeoJSON.coordsToLatLngs(geometry.coordinates, geometry.type === 'MultiPolygon' ? 2 : 1)

function lotStatus(mates) {
  if (!mates.length) return 'semImovel'
  return mates.some((p) => p.status === 'pendente') ? 'pendente' : 'ok'
}

function TooltipText({ mates, selected, geolot }) {
  if (!mates.length) {
    return (
      <>
        <strong>{geolot}</strong>
        <span>Lote sem imóvel nesta importação</span>
      </>
    )
  }
  const main = selected ?? mates.find((p) => p.status !== 'ok') ?? mates[0]
  return (
    <>
      <strong>{propertyLabel(main)}</strong>
      <span>{main.resumo}</span>
      {mates.length > 1 && <span className="tooltip-extra">{mates.length} inscrições neste lote</span>}
    </>
  )
}

function ZoomWatcher({ onZoom }) {
  const map = useMapEvents({ zoomend: () => onZoom(map.getZoom()) })
  return null
}

export default function MapView({ lots, byLot, selected, focus, onSelectLot }) {
  const [map, setMap] = useState(null)
  const [zoom, setZoom] = useState(4)
  const layers = useRef(new Map())

  const shapes = useMemo(
    () =>
      (lots?.features ?? []).map((f) => {
        const latlngs = toLatLngs(f.geometry)
        const [lng, lat] = f.properties.ponto
        return {
          geolot: f.properties.geolot,
          latlngs,
          bounds: L.latLngBounds(latlngs.flat(3)),
          point: [lat, lng],
        }
      }),
    [lots],
  )
  const shapeByLot = useMemo(() => new Map(shapes.map((s) => [s.geolot, s])), [shapes])
  const extent = useMemo(
    () => shapes.reduce((bounds, s) => bounds.extend(s.bounds), L.latLngBounds([])),
    [shapes],
  )

  // Enquadra a base inteira a cada importação.
  useEffect(() => {
    if (map && extent.isValid()) map.fitBounds(extent, FIT_OPTIONS)
  }, [map, extent])

  // Seleção feita na lista: enquadra o lote. Sem polígono, o mapa fica onde está.
  useEffect(() => {
    const shape = focus && shapeByLot.get(focus.geolot)
    if (map && shape) map.flyToBounds(shape.bounds, { padding: [80, 80], maxZoom: 18, duration: 0.6 })
  }, [map, focus, shapeByLot])

  const selectedLot = selected?.tem_poligono ? selected.geolot : null
  useEffect(() => {
    if (selectedLot) layers.current.get(selectedLot)?.bringToFront()
  }, [selectedLot, shapes])

  return (
    <div className="mapa-caixa">
      <MapContainer
        ref={setMap}
        center={BRAZIL_CENTER}
        zoom={4}
        zoomControl={false}
        attributionControl={false}
        className="mapa"
      >
        <TileLayer
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          maxZoom={19}
        />
        <AttributionControl position="bottomright" prefix={false} />
        <ZoomWatcher onZoom={setZoom} />

        {shapes.map((s) => {
          const mates = byLot.get(s.geolot) ?? []
          const status = lotStatus(mates)
          const isSelected = s.geolot === selectedLot
          return (
            <Polygon
              key={s.geolot}
              positions={s.latlngs}
              pathOptions={isSelected ? { ...LOT_STYLE[status], ...SELECTED_STYLE } : LOT_STYLE[status]}
              ref={(layer) => {
                if (layer) layers.current.set(s.geolot, layer)
                else layers.current.delete(s.geolot)
              }}
              eventHandlers={{ click: () => onSelectLot(s.geolot) }}
            >
              {isSelected ? (
                // Deslocado para cima para não cobrir o marcador "!" do lote.
                <Tooltip key="selecionado" permanent direction="top" offset={[0, -18]} className="tooltip-lote">
                  <TooltipText mates={mates} selected={selected} geolot={s.geolot} />
                </Tooltip>
              ) : (
                <Tooltip key="hover" sticky direction="top" className="tooltip-lote">
                  <TooltipText mates={mates} geolot={s.geolot} />
                </Tooltip>
              )}
            </Polygon>
          )
        })}

        {shapes.map((s) => {
          const mates = byLot.get(s.geolot) ?? []
          const isSelected = s.geolot === selectedLot
          const select = { click: () => onSelectLot(s.geolot) }
          if (lotStatus(mates) === 'pendente') {
            const title = mates.map(propertyLabel).join(', ')
            return (
              <Marker
                key={`pendente-${s.geolot}`}
                position={s.point}
                icon={isSelected ? PENDING_ICON_SELECTED : PENDING_ICON}
                title={title}
                alt={`Lote com pendência: ${title}`}
                zIndexOffset={isSelected ? 1000 : 0}
                eventHandlers={select}
              />
            )
          }
          if (zoom >= DOT_MAX_ZOOM) return null
          return (
            <CircleMarker
              key={`ponto-${s.geolot}`}
              center={s.point}
              radius={isSelected ? 7 : 4}
              pathOptions={isSelected ? DOT_SELECTED_STYLE : DOT_STYLE}
              eventHandlers={select}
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
        <button
          type="button"
          className="mapa-controles-grupo"
          aria-label="Voltar à extensão da base"
          title="Voltar à extensão da base"
          disabled={!extent.isValid()}
          onClick={() => map?.fitBounds(extent, FIT_OPTIONS)}
        >
          <IconExtent size={18} />
        </button>
      </div>

      {!lots && <p className="mapa-vazio">Importe imoveis.csv e lotes.geojson para ver os lotes.</p>}
      {selected && !selected.tem_poligono && (
        <p className="mapa-aviso" role="status">
          <IconNoGeometry size={18} />
          <span>
            <strong>{propertyLabel(selected)}</strong>: lote sem geometria. O imóvel não aparece no mapa.
          </span>
        </p>
      )}
    </div>
  )
}
