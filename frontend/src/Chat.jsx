import { useEffect, useRef, useState } from 'react'
import { askQuestion, explainIssue } from './api'
import { STATUS, propertyLabel, showValue } from './format'
import { IconBot, IconHome, IconSend } from './icons'

let lastId = 0
const nextId = () => ++lastId

const without = (obj, key) => {
  const copy = { ...obj }
  delete copy[key]
  return copy
}

function BotMessage({ title, tone, children }) {
  return (
    <div className={`msg bot${tone ? ` ${tone}` : ''}`}>
      <span className="avatar-bot" aria-hidden="true">
        <IconBot size={18} />
      </span>
      <div className="balao">
        {title && <span className="balao-titulo">{title}</span>}
        {children}
      </div>
    </div>
  )
}

function UserMessage({ children }) {
  return (
    <div className="msg usuario">
      <div className="balao">{children}</div>
    </div>
  )
}

function PropertyCard({ property, lotMates, onChoose }) {
  const status = STATUS[property.status]
  return (
    <div className="cartao-imovel">
      <span className="cartao-icone" aria-hidden="true">
        <IconHome size={20} />
      </span>
      <div className="cartao-texto">
        <span className="cartao-rotulo">Imóvel selecionado</span>
        <strong className="cartao-inscricao">{propertyLabel(property)}</strong>
        <span className="cartao-meta">
          <span>Lote {property.geolot ?? 'sem geolot'}</span>
          <span className={`tag ${status.tone}`}>{status.label}</span>
        </span>
        {lotMates.length > 1 && (
          <div className="cartao-escolha" role="group" aria-label="Inscrições neste lote">
            <span>{lotMates.length} inscrições neste lote:</span>
            {lotMates.map((p) => (
              <button
                key={p.chave}
                type="button"
                className={`chip${p.chave === property.chave ? ' ativo' : ''}`}
                aria-pressed={p.chave === property.chave}
                onClick={() => onChoose(p.chave)}
              >
                {propertyLabel(p)}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// Diagnóstico vindo do backend: aparece na hora, sem esperar o Ollama.
function Diagnosis({ issue, draft, onDraft, saving, error, onConfirm }) {
  const kind = issue.correcao.tipo
  const inputId = `correcao-${issue.codigo}`
  return (
    <div className="diagnostico">
      <BotMessage>{issue.mensagem}</BotMessage>
      <dl className="detalhe-campo">
        <div>
          <dt>Campo:</dt> <dd>{issue.rotulo}</dd>
        </div>
        <div>
          <dt>Valor atual:</dt> <dd>{showValue(issue.valor_atual)}</dd>
        </div>
      </dl>
      <BotMessage>
        {issue.acao}
        {issue.evidencia && <span className="balao-nota">Evidência: {issue.evidencia}</span>}
      </BotMessage>
      <p className="fonte">Fonte: {issue.fonte}</p>

      {kind === 'valor' && (
        <form
          className="correcao"
          onSubmit={(e) => {
            e.preventDefault()
            if (draft.trim()) onConfirm(draft)
          }}
        >
          <label htmlFor={inputId}>{issue.correcao.rotulo}</label>
          <input
            id={inputId}
            value={draft}
            onChange={(e) => onDraft(e.target.value)}
            placeholder={issue.correcao.placeholder}
            inputMode={issue.campo === 'cep' ? 'numeric' : undefined}
            autoComplete="off"
            disabled={saving}
          />
          <button type="submit" className="btn" disabled={saving || !draft.trim()}>
            {saving ? 'Revalidando…' : 'Confirmar e revalidar'}
          </button>
          {error && (
            <p className="mensagem-erro" role="alert">
              {error}
            </p>
          )}
        </form>
      )}
      {kind === 'remover' && (
        <div className="correcao">
          <p className="correcao-texto">Correção pela regra: retirar o valor de {issue.rotulo}.</p>
          <button type="button" className="btn" disabled={saving} onClick={() => onConfirm(null)}>
            {saving ? 'Revalidando…' : 'Confirmar e revalidar'}
          </button>
          {error && (
            <p className="mensagem-erro" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function ThreadMessage({ message: m, onRetry }) {
  if (m.kind === 'pergunta') return <UserMessage>{m.text}</UserMessage>
  if (m.kind === 'correcao') {
    return (
      <>
        <UserMessage>
          {m.after === null ? `${m.field}: valor retirado` : `${m.label}: ${m.after}`}
        </UserMessage>
        <BotMessage title="Revalidação">
          {m.status === 'ok' ? (
            <span className="tag ok">Passou nas regras testadas</span>
          ) : (
            <>Ainda há pendência: {m.remaining.join(', ')}.</>
          )}
          <span className="balao-nota">
            {m.field}: {showValue(m.before)} → {showValue(m.after)}
          </span>
        </BotMessage>
      </>
    )
  }
  const title = m.kind === 'explicacao' ? `Explicação · ${m.issueLabel}` : 'Resposta'
  if (m.state === 'loading') {
    return (
      <BotMessage title={title}>
        <span className="digitando" aria-hidden="true">
          <span />
          <span />
          <span />
        </span>
        <span className="balao-nota">Consultando o Ollama…</span>
      </BotMessage>
    )
  }
  if (m.state === 'error') {
    return (
      <BotMessage title={title} tone="aviso">
        Assistente local indisponível: {m.text}. A revisão manual continua com a orientação acima.
        {m.kind === 'explicacao' && (
          <button type="button" className="link" onClick={onRetry}>
            Tentar de novo
          </button>
        )}
      </BotMessage>
    )
  }
  return (
    <BotMessage title={title}>
      {m.text}
      {m.actions?.length > 0 && (
        <ul className="balao-acoes">
          {m.actions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
      )}
      <span className="balao-nota">
        {m.source ? `Fonte: ${m.source} · ` : ''}Gerado por {m.model} no Ollama local
      </span>
    </BotMessage>
  )
}

export default function Chat({ importId, property, lotMates, onChoose, onConfirm, assistant, onCheckAssistant }) {
  const [threads, setThreads] = useState({}) // mensagens por imóvel: "<importação>|<chave>"
  const [drafts, setDrafts] = useState({}) // valor digitado por pendência
  const [saving, setSaving] = useState({})
  const [errors, setErrors] = useState({})
  const [question, setQuestion] = useState('')
  const requested = useRef(new Set())
  const bodyRef = useRef(null)
  const scrollToEnd = useRef(false)

  const threadKey = property && importId ? `${importId}|${property.chave}` : null
  const thread = (threadKey && threads[threadKey]) || []
  const issues = property?.pendencias ?? []
  const issuesSignature = issues.map((p) => `${p.codigo}=${p.valor_atual ?? ''}`).join(';')

  // Toda resposta é gravada na conversa do imóvel que a pediu, então uma resposta
  // atrasada nunca aparece no imóvel que estiver selecionado depois.
  const append = (key, message) =>
    setThreads((prev) => ({ ...prev, [key]: [...(prev[key] ?? []), message] }))
  const update = (key, id, patch) =>
    setThreads((prev) => ({
      ...prev,
      [key]: (prev[key] ?? []).map((m) => (m.id === id ? { ...m, ...patch } : m)),
    }))

  function explain(key, chave, issue, id) {
    explainIssue(importId, chave, issue.codigo)
      .then((r) =>
        update(key, id, { state: 'done', text: r.explicacao, actions: r.acoes, source: r.fonte, model: r.modelo }),
      )
      .catch((e) => update(key, id, { state: 'error', text: e.message }))
  }

  // Um clique basta: ao selecionar um imóvel com pendência, a explicação é pedida.
  useEffect(() => {
    if (!threadKey || assistant.disponivel === false) return
    for (const issue of issues) {
      const tag = `${threadKey}|${issue.codigo}|${issue.valor_atual ?? ''}`
      if (requested.current.has(tag)) continue
      requested.current.add(tag)
      const id = nextId()
      append(threadKey, {
        id,
        kind: 'explicacao',
        codigo: issue.codigo,
        issueLabel: issue.resumo,
        state: 'loading',
      })
      explain(threadKey, property.chave, issue, id)
    }
    // Só reage à troca de imóvel ou de pendências (issuesSignature), não a cada render.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [threadKey, issuesSignature, assistant.disponivel])

  useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0
  }, [threadKey])

  useEffect(() => {
    if (scrollToEnd.current && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
      scrollToEnd.current = false
    }
  }, [thread.length])

  function retry(message) {
    const issue = issues.find((p) => p.codigo === message.codigo)
    if (!issue) return
    update(threadKey, message.id, { state: 'loading' })
    explain(threadKey, property.chave, issue, message.id)
  }

  async function confirm(issue, value) {
    const key = threadKey
    const tag = `${key}|${issue.codigo}`
    setSaving((s) => ({ ...s, [tag]: true }))
    setErrors((e) => without(e, tag))
    try {
      const result = await onConfirm(property.chave, issue.campo, value)
      scrollToEnd.current = true
      append(key, {
        id: nextId(),
        kind: 'correcao',
        field: issue.rotulo,
        label: issue.correcao.rotulo,
        before: result.alteracao.antes,
        after: result.alteracao.depois,
        status: result.imovel.status,
        remaining: result.imovel.pendencias.map((p) => p.resumo),
      })
      setDrafts((d) => without(d, tag))
    } catch (e) {
      setErrors((er) => ({ ...er, [tag]: `Não foi possível confirmar: ${e.message}` }))
    } finally {
      setSaving((s) => without(s, tag))
    }
  }

  async function ask(event) {
    event.preventDefault()
    const text = question.trim()
    if (!text || !threadKey) return
    const key = threadKey
    const id = nextId()
    setQuestion('')
    scrollToEnd.current = true
    append(key, { id: nextId(), kind: 'pergunta', text })
    append(key, { id, kind: 'resposta', state: 'loading' })
    try {
      const r = await askQuestion(importId, property.chave, text)
      update(key, id, { state: 'done', text: r.resposta, model: r.modelo })
    } catch (e) {
      update(key, id, { state: 'error', text: e.message })
    }
  }

  const statusText = assistant.disponivel
    ? `Ollama local · ${assistant.modelo}`
    : assistant.disponivel === false
      ? 'Ollama indisponível · revisão manual'
      : 'Verificando o Ollama…'
  const showOfflineNote =
    assistant.disponivel === false && issues.length > 0 && !thread.some((m) => m.kind === 'explicacao')

  return (
    <section className="assistente" aria-labelledby="titulo-assistente">
      <header className="assistente-cabecalho">
        <h2 id="titulo-assistente" className="secao-titulo">
          Assistente de revisão
        </h2>
        <p
          className={`status-ollama${assistant.disponivel ? ' on' : assistant.disponivel === false ? ' off' : ''}`}
          title={assistant.detalhe}
        >
          <span className="ponto" aria-hidden="true" />
          {statusText}
        </p>
      </header>

      <div className="assistente-corpo" ref={bodyRef}>
        {!property ? (
          <div className="assistente-vazio">
            <IconBot size={28} />
            <p>Selecione um imóvel no mapa ou na lista</p>
          </div>
        ) : (
          <>
            <PropertyCard property={property} lotMates={lotMates} onChoose={onChoose} />
            {issues.length === 0 && (
              <BotMessage>
                Este imóvel passou nas regras testadas. <span className="tag ok">Sem pendência</span>
              </BotMessage>
            )}
            {issues.map((issue) => {
              const tag = `${threadKey}|${issue.codigo}`
              return (
                <Diagnosis
                  key={issue.codigo}
                  issue={issue}
                  draft={drafts[tag] ?? ''}
                  onDraft={(v) => setDrafts((d) => ({ ...d, [tag]: v }))}
                  saving={Boolean(saving[tag])}
                  error={errors[tag]}
                  onConfirm={(value) => confirm(issue, value)}
                />
              )
            })}
            {showOfflineNote && (
              <BotMessage tone="aviso">
                Assistente local indisponível: {assistant.detalhe}. A revisão manual continua com a
                orientação acima.
                <button type="button" className="link" onClick={onCheckAssistant}>
                  Verificar de novo
                </button>
              </BotMessage>
            )}
            <div className="conversa" aria-live="polite">
              {thread.map((m) => (
                <ThreadMessage key={m.id} message={m} onRetry={() => retry(m)} />
              ))}
            </div>
          </>
        )}
      </div>

      <form className="composer" onSubmit={ask}>
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={property ? 'Pergunte sobre este imóvel' : 'Selecione um imóvel no mapa ou na lista'}
          aria-label="Pergunte sobre este imóvel"
          maxLength={500}
          disabled={!property}
        />
        <button type="submit" className="btn-icone" aria-label="Enviar pergunta" disabled={!property || !question.trim()}>
          <IconSend size={18} />
        </button>
      </form>
    </section>
  )
}
