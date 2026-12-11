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

export const importarSinter = ({ cadastro, lotes, referencia }) => {
  const form = new FormData()
  form.append('cadastro', cadastro)
  form.append('lotes', lotes)
  if (referencia) form.append('referencia', referencia)
  return request('/api/importacoes', { method: 'POST', body: form })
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
