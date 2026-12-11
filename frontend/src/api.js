// Contrato assumido com o backend (ajustar quando a API existir):
//   GET    /api/documents          -> [{ id, name, size, uploaded_at }]
//   POST   /api/documents          (multipart, campo "file") -> documento criado
//   DELETE /api/documents/:id
//   GET    /api/models             -> modelos carregados no llama.cpp.
//                                     O backend consulta o /v1/models do servidor
//                                     llama.cpp e repassa a lista. Aceita tanto o
//                                     formato OpenAI { data: [{ id }] } quanto
//                                     [{ name }] ou ["nome"].
//   POST   /api/chat  { model, message, session_id }
//                                  -> { answer, context: [{ source, text }] }
//
// Pré-validador Sinter (aba Mapa), separado do RAG:
//   POST   /api/importacoes        (multipart: cadastro .csv, lotes .geojson, referencia .csv opcional)
//                                  -> { id, imoveis, lotes, status, avisos }
//   GET    /api/importacoes/:id/imoveis
//                                  -> { importacao, contadores, extensao, imoveis, mapa }
//   PATCH  /api/importacoes/:id/imoveis/:inscricao  { campo, valor, fonte, observacao }
//                                  -> { imovel, correcao, resolvidas, novas }
//   POST   /api/assistente/explicar   { importacao_id, inscricao, pendencia_id }
//   POST   /api/assistente/perguntar  { importacao_id, inscricao, pergunta }
//   GET    /api/assistente/status  -> { online }

async function request(url, options) {
  const res = await fetch(url, options)
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let detail = body
    try {
      // FastAPI responde { "detail": "mensagem" } (ou uma lista, em erros de validação)
      const parsed = JSON.parse(body).detail
      if (parsed) detail = typeof parsed === 'string' ? parsed : JSON.stringify(parsed)
    } catch {
      // corpo não é JSON: mantém o texto
    }
    throw new Error(detail || `Erro ${res.status}`)
  }
  return res.status === 204 ? null : res.json()
}

export const listDocuments = () => request('/api/documents')

export const uploadDocument = (file) => {
  const form = new FormData()
  form.append('file', file)
  return request('/api/documents', { method: 'POST', body: form })
}

export const deleteDocument = (id) =>
  request(`/api/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })

// Normaliza a resposta do llama.cpp (/v1/models, formato OpenAI) e variações,
// sempre para [{ name }].
export const listModels = async () => {
  const data = await request('/api/models')
  const items = Array.isArray(data) ? data : data?.data || []
  return items
    .map((m) => (typeof m === 'string' ? m : m.id || m.name))
    .filter(Boolean)
    .map((name) => ({ name }))
}

const enviarJson = (url, method, payload) =>
  request(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const sendChat = (payload) => enviarJson('/api/chat', 'POST', payload)

// ---------- Pré-validador Sinter ----------

const SEM_BACKEND = 'Não foi possível falar com o backend. Confira se ele está rodando na porta 8000.'

// FastAPI devolve { detail: "texto" } ou, em erros de validação, { detail: [{ msg }] }.
const detalheDe = (corpo, status) => {
  const d = corpo?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return d.map((x) => x.msg).join('; ')
  return `Erro ${status}`
}

// XMLHttpRequest em vez de fetch para acompanhar o progresso do envio.
// onProgresso recebe { fase: 'envio', valor: 0..1 } e depois { fase: 'validacao' }.
export function importarSinter({ cadastro, lotes, referencia }, onProgresso) {
  return new Promise((resolve, reject) => {
    const form = new FormData()
    form.append('cadastro', cadastro)
    form.append('lotes', lotes)
    if (referencia) form.append('referencia', referencia)
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/importacoes')
    xhr.responseType = 'json'
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgresso?.({ fase: 'envio', valor: e.loaded / e.total })
    }
    xhr.upload.onload = () => onProgresso?.({ fase: 'validacao' })
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response)
      else reject(new Error(detalheDe(xhr.response, xhr.status)))
    }
    xhr.onerror = () => reject(new Error(SEM_BACKEND))
    xhr.send(form)
  })
}

export const listarImoveis = (importacaoId) =>
  request(`/api/importacoes/${encodeURIComponent(importacaoId)}/imoveis`)

export const corrigirImovel = (importacaoId, identificador, correcao) =>
  enviarJson(
    `/api/importacoes/${encodeURIComponent(importacaoId)}/imoveis/${encodeURIComponent(identificador)}`,
    'PATCH',
    correcao,
  )

export const explicarPendencia = (payload) =>
  enviarJson('/api/assistente/explicar', 'POST', payload)

export const perguntarAssistente = (payload) =>
  enviarJson('/api/assistente/perguntar', 'POST', payload)

export const statusAssistente = () => request('/api/assistente/status')

export const MAX_DOCUMENTS = 10
export const ALLOWED_EXTENSIONS = ['pdf', 'docx', 'csv']
