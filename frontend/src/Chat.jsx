import { useEffect, useRef, useState } from 'react'
import { listModels, sendChat } from './api'

const DEFAULT_MODELS = [{ name: 'ollmoe' }]

export default function Chat({
  storageKey = 'chat-history',
  sessionKey = 'session-id',
  title = 'Chatbot',
  onResult,
}) {
  const [messages, setMessages] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey)) || []
    } catch {
      return []
    }
  })
  const [models, setModels] = useState(DEFAULT_MODELS)
  const [model, setModel] = useState(DEFAULT_MODELS[0].name)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [contextOf, setContextOf] = useState(null) // índice da mensagem com contexto aberto
  const [sessionId] = useState(() => {
    const saved = localStorage.getItem(sessionKey)
    if (saved) return saved
    const id = crypto.randomUUID()
    localStorage.setItem(sessionKey, id)
    return id
  })
  const endRef = useRef(null)

  useEffect(() => {
    listModels()
      .then((list) => {
        if (list?.length) {
          setModels(list)
          setModel((current) =>
            list.some((m) => m.name === current) ? current : list[0].name,
          )
        }
      })
      .catch(() => {}) // mantém o modelo padrão
  }, [])

  useEffect(() => {
    localStorage.setItem(storageKey, JSON.stringify(messages))
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, storageKey])

  async function onSubmit(event) {
    event.preventDefault()
    const text = input.trim()
    if (!text || loading) return

    setInput('')
    setError('')
    setMessages((prev) => [...prev, { role: 'user', text }])
    setLoading(true)
    try {
      const res = await sendChat({ model, message: text, session_id: sessionId })
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: res.answer, context: res.context || [], model },
      ])
      onResult?.(res) // permite à aba do mapa reagir a locais retornados
    } catch (e) {
      setError(`Falha ao consultar o modelo: ${e.message}`)
    } finally {
      setLoading(false)
    }
  }

  function clearHistory() {
    setMessages([])
    setContextOf(null)
  }

  return (
    <section className="panel chat">
      <header className="panel-header">
        <h2>{title}</h2>
        <div className="toolbar">
          <label className="select-wrap">
            Modelo
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              {models.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <button className="link" onClick={clearHistory} disabled={!messages.length}>
            Limpar histórico
          </button>
        </div>
      </header>

      <div className="messages">
        {messages.length === 0 && (
          <div className="empty-state">
            <span className="big-icon">💬</span>
            Faça uma pergunta sobre os documentos.
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="avatar">{m.role === 'user' ? '🙂' : '🤖'}</div>
            <div>
              <div className="bubble">{m.text}</div>
              {m.role === 'assistant' && (
                <div className="meta">
                  {m.model && <span className="muted">{m.model}</span>}
                  {m.context?.length > 0 && (
                    <button
                      className="link"
                      onClick={() => setContextOf(contextOf === i ? null : i)}
                    >
                      {contextOf === i ? 'Ocultar contexto' : `Ver contexto (${m.context.length})`}
                    </button>
                  )}
                </div>
              )}
              {contextOf === i && (
                <ul className="context">
                  {m.context.map((c, j) => (
                    <li key={j}>
                      <strong>{c.source}</strong>
                      <p>{c.text}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="msg assistant">
            <div className="avatar">🤖</div>
            <div className="bubble typing">
              <span />
              <span />
              <span />
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {error && <p className="error">{error}</p>}

      <form className="composer" onSubmit={onSubmit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Digite sua mensagem…"
          disabled={loading}
        />
        <button className="btn" type="submit" disabled={loading || !input.trim()}>
          Enviar
        </button>
      </form>
    </section>
  )
}
