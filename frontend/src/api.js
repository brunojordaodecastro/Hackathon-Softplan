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
//                                  -> { answer, context: [{ source, text }],
//                                       locations?: [{ id, name, lat, lng, description, source }] }
//   GET    /api/locations          -> pontos geográficos extraídos dos documentos:
//                                     [{ id, name, lat, lng, description, source }]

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

export const listLocations = () => request('/api/locations')

export const sendChat = (payload) =>
  request('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const MAX_DOCUMENTS = 10
export const ALLOWED_EXTENSIONS = ['pdf', 'docx', 'csv']
