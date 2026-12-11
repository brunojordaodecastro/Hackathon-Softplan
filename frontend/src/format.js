const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

// "11 dez 2026 · 14:32", no fuso do navegador.
export function formatarDataHora(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const hora = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  return `${d.getDate()} ${MESES[d.getMonth()]} ${d.getFullYear()} · ${hora}`
}

export const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`

export const formatarTamanho = (bytes) =>
  bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`

// valor_observado: null = coluna ausente no arquivo; '' = campo vazio.
export const valorLegivel = (v) =>
  v === null || v === undefined ? 'coluna ausente no arquivo' : v === '' ? 'vazio' : v

export const rotuloImovel = (i) => i.inscricao_imobiliaria || i.identificador

// Status devolvidos pelo backend e o tom de cor de cada um.
export const STATUS = {
  pendente: { rotulo: 'Com pendência', tom: 'erro' },
  alerta: { rotulo: 'Alerta de mapa', tom: 'alerta' },
  passou: { rotulo: 'Passou nas regras testadas', tom: 'ok' },
}
