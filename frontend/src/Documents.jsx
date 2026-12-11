import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ALLOWED_EXTENSIONS,
  MAX_DOCUMENTS,
  deleteDocument,
  listDocuments,
  uploadDocument,
} from './api'

const extOf = (name) => name.split('.').pop().toLowerCase()

const formatSize = (bytes) =>
  bytes < 1024 * 1024
    ? `${(bytes / 1024).toFixed(1)} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`

export default function Documents() {
  const [docs, setDocs] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef(null)

  const refresh = useCallback(async () => {
    try {
      setDocs(await listDocuments())
      setError('')
    } catch (e) {
      setError(`Não foi possível carregar os documentos: ${e.message}`)
    }
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  const full = docs.length >= MAX_DOCUMENTS

  const ingest = useCallback(
    async (fileList) => {
      const files = Array.from(fileList)
      if (!files.length) return

      const free = MAX_DOCUMENTS - docs.length
      const problems = []
      const valid = []

      for (const file of files) {
        if (!ALLOWED_EXTENSIONS.includes(extOf(file.name))) {
          problems.push(`${file.name}: formato não permitido`)
        } else if (valid.length >= free) {
          problems.push(`${file.name}: limite de ${MAX_DOCUMENTS} documentos`)
        } else {
          valid.push(file)
        }
      }

      setBusy(true)
      for (const file of valid) {
        try {
          await uploadDocument(file)
        } catch (e) {
          problems.push(`${file.name}: ${e.message}`)
        }
      }
      await refresh()
      setBusy(false)
      setError(problems.join(' | '))
    },
    [docs.length, refresh],
  )

  function onDrop(event) {
    event.preventDefault()
    setDragging(false)
    if (!busy && !full) ingest(event.dataTransfer.files)
  }

  async function onDelete(id) {
    try {
      await deleteDocument(id)
      await refresh()
    } catch (e) {
      setError(`Falha ao remover: ${e.message}`)
    }
  }

  return (
    <section className="panel">
      <header className="panel-header">
        <h2>Documentos</h2>
        <span className="muted">
          {docs.length} de {MAX_DOCUMENTS}
        </span>
      </header>

      <div className="capacity-bar" aria-hidden="true">
        <span style={{ width: `${(docs.length / MAX_DOCUMENTS) * 100}%` }} />
      </div>

      <input
        ref={inputRef}
        type="file"
        multiple
        hidden
        accept={ALLOWED_EXTENSIONS.map((e) => `.${e}`).join(',')}
        onChange={(e) => {
          ingest(e.target.files)
          e.target.value = ''
        }}
      />

      <div
        className={`dropzone${dragging ? ' drag' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          if (!full) setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <div className="up-icon">⬆️</div>
        <p>{full ? 'Limite de documentos atingido' : 'Arraste arquivos aqui'}</p>
        <p className="hint">Formatos aceitos: PDF, DOCX e CSV</p>
        <button className="btn" onClick={() => inputRef.current.click()} disabled={busy || full}>
          {busy ? 'Enviando…' : 'Selecionar arquivos'}
        </button>
      </div>

      {error && <p className="error">{error}</p>}

      {docs.length === 0 ? (
        <p className="empty" style={{ marginTop: 20 }}>
          Nenhum documento nesta sessão.
        </p>
      ) : (
        <ul className="doc-list">
          {docs.map((d) => (
            <li key={d.id}>
              <span className={`file-icon ${extOf(d.name)}`}>{extOf(d.name)}</span>
              <span className="doc-name">{d.name}</span>
              {d.size ? <span className="doc-size">{formatSize(d.size)}</span> : null}
              <button className="link ghost-danger" onClick={() => onDelete(d.id)}>
                Remover
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
