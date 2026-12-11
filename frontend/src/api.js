// Contrato com o backend (backend/sinter/api.py). O Vite encaminha /api para a porta 8000.
//   POST  /api/importacoes                      multipart: imoveis (CSV) e lotes (GeoJSON)
//         -> { id, criada_em, arquivos: { imoveis, lotes }, resumo, lotes: FeatureCollection }
//   GET   /api/importacoes/:id/imoveis          -> { resumo, imoveis: [imovel] }
//   PATCH /api/importacoes/:id/imoveis/:chave   { campo, valor } -> { imovel, resumo, alteracao }
//   POST  /api/assistente/explicar              { importacao_id, chave, codigo }
//                                               -> { chave, codigo, explicacao, acoes, fonte, modelo }
//   POST  /api/assistente/perguntar             { importacao_id, chave, pergunta }
//                                               -> { chave, resposta, modelo }
//   GET   /api/assistente/status                -> { disponivel, modelo, detalhe }

const OFFLINE = 'Não foi possível falar com o backend. Confira se ele está rodando na porta 8000.'

// FastAPI devolve { detail: "texto" } ou, em erros de validação, { detail: [{ msg }] }.
function detailOf(body, status) {
  const detail = body?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join('; ')
  return `Erro ${status}`
}

async function request(url, options) {
  let res
  try {
    res = await fetch(url, options)
  } catch {
    throw new Error(OFFLINE)
  }
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new Error(detailOf(body, res.status))
  return body
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

// XMLHttpRequest em vez de fetch para ter o progresso do envio.
export function importFiles(imoveis, lotes, onProgress) {
  return new Promise((resolve, reject) => {
    const form = new FormData()
    form.append('imoveis', imoveis)
    form.append('lotes', lotes)
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/importacoes')
    xhr.responseType = 'json'
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.({ phase: 'upload', value: e.loaded / e.total })
    }
    xhr.upload.onload = () => onProgress?.({ phase: 'validate' })
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response)
      else reject(new Error(detailOf(xhr.response, xhr.status)))
    }
    xhr.onerror = () => reject(new Error(OFFLINE))
    xhr.send(form)
  })
}

export const listProperties = (importId) =>
  request(`/api/importacoes/${encodeURIComponent(importId)}/imoveis`)

export const correctProperty = (importId, key, campo, valor) =>
  request(
    `/api/importacoes/${encodeURIComponent(importId)}/imoveis/${encodeURIComponent(key)}`,
    json('PATCH', { campo, valor }),
  )

export const explainIssue = (importId, key, codigo) =>
  request('/api/assistente/explicar', json('POST', { importacao_id: importId, chave: key, codigo }))

export const askQuestion = (importId, key, pergunta) =>
  request('/api/assistente/perguntar', json('POST', { importacao_id: importId, chave: key, pergunta }))

export const assistantStatus = () => request('/api/assistente/status')
