const MONTHS = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

// "11 dez 2026 · 14:32", no fuso do navegador.
export function formatDateTime(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const time = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()} · ${time}`
}

export const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

export const formatSize = (bytes) =>
  bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`

export const showValue = (value) => (value === null || value === undefined || value === '' ? 'vazio' : value)

// Estados devolvidos pelo backend e o tom de cor do guia visual.
export const STATUS = {
  pendente: { label: 'Pendência cadastral', tone: 'erro' },
  alerta: { label: 'Alerta de mapa', tone: 'alerta' },
  ok: { label: 'Passou nas regras testadas', tone: 'ok' },
}

export const propertyLabel = (p) => p.inscricao ?? `Linha ${p.linha}`
