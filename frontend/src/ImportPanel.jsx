import { useRef, useState } from 'react'
import { importFiles } from './api'
import { formatSize } from './format'
import { IconCheck, IconError, IconFile, IconUpload } from './icons'

const isCsv = (name) => /\.csv$/i.test(name)
const isGeoJson = (name) => /\.(geo)?json$/i.test(name)

// Separa os arquivos escolhidos: um CSV de imóveis e um GeoJSON de lotes.
function classify(fileList, current) {
  const next = { ...current }
  const notes = []
  for (const file of fileList) {
    if (/gabarito/i.test(file.name)) {
      notes.push(`${file.name} ficou de fora: o gabarito serve só para conferir o teste.`)
    } else if (isCsv(file.name)) {
      next.imoveis = file
    } else if (isGeoJson(file.name)) {
      next.lotes = file
    } else {
      notes.push(`${file.name} foi ignorado: use imoveis.csv e lotes.geojson.`)
    }
  }
  return { next, notes }
}

function FileChip({ expected, file, phase }) {
  if (!file) {
    return (
      <li className="arquivo faltando">
        <IconFile size={18} />
        <span className="arquivo-nome">Falta {expected}</span>
      </li>
    )
  }
  let state = null
  if (phase === 'done') state = <IconCheck size={20} className="arquivo-ok" aria-label="Importado" />
  else if (phase === 'error') state = <IconError size={20} className="arquivo-erro" aria-label="Erro" />
  else if (phase === 'upload' || phase === 'validate') state = <span className="spinner" aria-hidden="true" />
  return (
    <li className="arquivo">
      <IconFile size={18} />
      <span className="arquivo-nome" title={file.name}>
        {file.name}
      </span>
      <span className="arquivo-tamanho">{formatSize(file.size)}</span>
      {state}
    </li>
  )
}

export default function ImportPanel({ onImported }) {
  const [files, setFiles] = useState({ imoveis: null, lotes: null })
  const [phase, setPhase] = useState('idle') // idle | upload | validate | done | error
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState('')
  const [notes, setNotes] = useState([])
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef(null)
  const busy = phase === 'upload' || phase === 'validate'

  async function run(selected) {
    setPhase('upload')
    setProgress(0)
    setError('')
    try {
      const result = await importFiles(selected.imoveis, selected.lotes, ({ phase: p, value }) => {
        if (p === 'upload') setProgress(value)
        else setPhase('validate')
      })
      setPhase('validate')
      await onImported(result)
      setPhase('done')
    } catch (e) {
      setPhase('error')
      setError(e.message)
    }
  }

  function accept(fileList) {
    if (busy) return
    const { next, notes: ignored } = classify(Array.from(fileList), files)
    setFiles(next)
    setNotes(ignored)
    if (next.imoveis && next.lotes) {
      run(next)
    } else {
      setPhase('idle')
      setError('')
    }
  }

  const hasFiles = files.imoveis || files.lotes

  return (
    <section className="importacao" aria-labelledby="titulo-importacao">
      <h2 id="titulo-importacao" className="secao-titulo">
        Importação
      </h2>
      <input
        ref={inputRef}
        type="file"
        multiple
        hidden
        accept=".csv,.geojson,.json"
        onChange={(e) => {
          accept(e.target.files)
          e.target.value = ''
        }}
      />
      <button
        type="button"
        className={`dropzone${dragging ? ' arrastando' : ''}`}
        disabled={busy}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          accept(e.dataTransfer.files)
        }}
      >
        <IconUpload size={22} />
        <span className="dropzone-titulo">Selecionar arquivos</span>
        <span className="dropzone-dica">ou arraste imoveis.csv e lotes.geojson</span>
      </button>

      {hasFiles && (
        <ul className="arquivos">
          <FileChip expected="imoveis.csv" file={files.imoveis} phase={phase} />
          <FileChip expected="lotes.geojson" file={files.lotes} phase={phase} />
        </ul>
      )}

      {busy && (
        <div className="progresso-bloco">
          <div
            className={`progresso${phase === 'validate' ? ' indeterminado' : ''}`}
            role="progressbar"
            aria-label="Progresso da importação"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={phase === 'upload' ? Math.round(progress * 100) : undefined}
          >
            <span style={phase === 'upload' ? { width: `${Math.round(progress * 100)}%` } : undefined} />
          </div>
          <span className="progresso-texto">
            {phase === 'upload' ? `Enviando ${Math.round(progress * 100)}%` : 'Validando no backend…'}
          </span>
        </div>
      )}

      {error && (
        <p className="mensagem-erro" role="alert">
          {error}
        </p>
      )}
      {notes.map((note) => (
        <p key={note} className="mensagem-nota">
          {note}
        </p>
      ))}
    </section>
  )
}
