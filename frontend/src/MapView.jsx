import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MapContainer, Marker, Popup, TileLayer, useMap } from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Chat from './Chat'
import { listLocations } from './api'

// Corrige os ícones padrão do Leaflet, que não carregam sob bundlers.
import markerIcon from 'leaflet/dist/images/marker-icon.png'
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png'
import markerShadow from 'leaflet/dist/images/marker-shadow.png'

L.Icon.Default.mergeOptions({
  iconRetinaUrl: markerIcon2x,
  iconUrl: markerIcon,
  shadowUrl: markerShadow,
})

const BRAZIL_CENTER = [-14.235, -51.925]

// Ajusta a visão do mapa para enquadrar os pontos sempre que eles mudam.
function FitBounds({ points }) {
  const map = useMap()
  useEffect(() => {
    if (!points.length) return
    if (points.length === 1) {
      map.setView([points[0].lat, points[0].lng], 12)
    } else {
      map.fitBounds(
        points.map((p) => [p.lat, p.lng]),
        { padding: [40, 40] },
      )
    }
  }, [points, map])
  return null
}

const hasCoords = (p) => Number.isFinite(p?.lat) && Number.isFinite(p?.lng)

export default function MapView() {
  const [locations, setLocations] = useState([])
  const [error, setError] = useState('')
  const [highlighted, setHighlighted] = useState([]) // ids retornados pela última resposta
  const markerRefs = useRef({})

  useEffect(() => {
    listLocations()
      .then((list) => setLocations((list || []).filter(hasCoords)))
      .catch((e) => setError(`Não foi possível carregar os locais: ${e.message}`))
  }, [])

  // Quando o chat retorna locais, mescla com os existentes e os destaca.
  const onResult = useCallback((res) => {
    const found = (res?.locations || []).filter(hasCoords)
    if (!found.length) return
    setLocations((prev) => {
      const byId = new Map(prev.map((p) => [p.id ?? `${p.lat},${p.lng}`, p]))
      for (const p of found) byId.set(p.id ?? `${p.lat},${p.lng}`, p)
      return [...byId.values()]
    })
    setHighlighted(found.map((p) => p.id ?? `${p.lat},${p.lng}`))
  }, [])

  const focusPoints = useMemo(() => {
    if (!highlighted.length) return locations
    const set = new Set(highlighted)
    const subset = locations.filter((p) => set.has(p.id ?? `${p.lat},${p.lng}`))
    return subset.length ? subset : locations
  }, [locations, highlighted])

  return (
    <div className="map-layout">
      <div className="map-chat">
        <Chat
          title="Chat do mapa"
          storageKey="map-chat-history"
          sessionKey="map-session-id"
          onResult={onResult}
        />
      </div>

      <section className="panel map-panel">
        <header className="panel-header">
          <h2>Mapa</h2>
          <span className="muted">{locations.length} ponto(s)</span>
        </header>
        {error && <p className="error">{error}</p>}
        <div className="map-canvas">
          <MapContainer center={BRAZIL_CENTER} zoom={4} scrollWheelZoom className="leaflet-root">
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            <FitBounds points={focusPoints} />
            {locations.map((p) => {
              const key = p.id ?? `${p.lat},${p.lng}`
              return (
                <Marker
                  key={key}
                  position={[p.lat, p.lng]}
                  ref={(m) => {
                    if (m) markerRefs.current[key] = m
                  }}
                >
                  <Popup>
                    <strong>{p.name}</strong>
                    {p.description && <p>{p.description}</p>}
                    {p.source && <small>Fonte: {p.source}</small>}
                  </Popup>
                </Marker>
              )
            })}
          </MapContainer>
        </div>
      </section>
    </div>
  )
}
