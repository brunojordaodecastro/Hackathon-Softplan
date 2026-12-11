import { useRef, useState } from 'react'
import { importarSinter } from '../api'
import { formatarDataHora, formatarTamanho } from '../format'
import { IconCheck, IconError, IconFile, IconUpload } from '../icons'

const PAPEIS = [
  ['cadastro', 'Cadastro (CSV)'],
  ['lotes', 'Lotes (GeoJSON)'],
  ['referencia', 'Referência (CSV original, opcional)'],
]

const extensao = (nome) => nome.split('.').pop().toLowerCase()

// Separa os arquivos por papel: .geojson vira lotes; o CSV cujo nome sugere
// "original"/"referência" vira evidência; o outro CSV é o cadastro.
function classificar(lista, atual) {
  const novo = { ...atual }
  const notas = []
  const csvs = []
  for (const f of lista) {
    const ext = extensao(f.name)
    if (/gabarito/i.test(f.name)) notas.push(`${f.name} ficou de fora: o gabarito serve só para conferir o teste.`)
    else if (ext === 'geojson' || ext === 'json') novo.lotes = f
    else if (ext === 'csv') csvs.push(f)
    else notas.push(`${f.name} foi ignorado: envie o CSV do cadastro e o GeoJSON dos lotes.`)
  }
  if (csvs.length) {
    const ref = csvs.find((f) => /original|refer/i.test(f.name))
    const cad = csvs.find((f) => f !== ref)
    if (cad) novo.cadastro = cad
    if (ref) novo.referencia = ref
    else if (csvs.length > 1) novo.referencia = csvs[1]
  }
  return { novo, notas }
}

function Arquivo({ rotulo, arquivo, fase }) {
  let estado = null
  if (arquivo && fase === 'pronto') estado = <IconCheck size={18} className="arquivo-ok" aria-label="Importado" />
  else if (arquivo && fase === 'erro') estado = <IconError size={18} className="arquivo-erro" aria-label="Erro" />
  else if (arquivo && (fase === 'envio' || fase === 'validacao')) estado = <span className="spinner" aria-hidden="true" />
  return (
    <li className={`arquivo${arquivo ? '' : ' faltando'}`}>
      <IconFile size={16} />
      <span className="arquivo-texto">
        <span className="arquivo-papel">{rotulo}</span>
        <span className="arquivo-nome" title={arquivo?.name}>
          {arquivo?.name ?? '—'}
        </span>
      </span>
      {arquivo && <span className="arquivo-tamanho">{formatarTamanho(arquivo.size)}</span>}
      {estado}
    </li>
  )
}

// Importa assim que cadastro e lotes estão escolhidos. A referência só entra
// se vier junto na mesma seleção (ou em uma seleção anterior).
export default function ImportacaoPanel({ importacao, onImportado }) {
  const [arquivos, setArquivos] = useState({ cadastro: null, lotes: null, referencia: null })
  const [fase, setFase] = useState('ocioso') // ocioso | envio | validacao | pronto | erro
  const [progresso, setProgresso] = useState(0)
  const [erro, setErro] = useState('')
  const [notas, setNotas] = useState([])
  const [avisos, setAvisos] = useState([])
  const [arrastando, setArrastando] = useState(false)
  const inputRef = useRef(null)
  const ocupado = fase === 'envio' || fase === 'validacao'

  async function importar(selecao) {
    setFase('envio')
    setProgresso(0)
    setErro('')
    try {
      const r = await importarSinter(selecao, ({ fase: f, valor }) => {
        if (f === 'envio') setProgresso(valor)
        else setFase('validacao')
      })
      setFase('validacao')
      setAvisos(r.avisos || [])
      await onImportado(r)
      setFase('pronto')
    } catch (e) {
      setFase('erro')
      setErro(e.message)
    }
  }

  function aceitar(lista) {
    if (ocupado) return
    const { novo, notas: ignorados } = classificar(Array.from(lista), arquivos)
    setArquivos(novo)
    setNotas(ignorados)
    if (novo.cadastro && novo.lotes) importar(novo)
    else {
      setFase('ocioso')
      setErro('')
    }
  }

  function trocar() {
    const novo = { ...arquivos, cadastro: arquivos.referencia, referencia: arquivos.cadastro }
    setArquivos(novo)
    importar(novo)
  }

  const temArquivos = arquivos.cadastro || arquivos.lotes || arquivos.referencia

  return (
    <section className="panel sinter-importacao" aria-labelledby="titulo-importacao">
      <h2 id="titulo-importacao">Importação</h2>
      <input
        ref={inputRef}
        type="file"
        multiple
        hidden
        accept=".csv,.geojson,.json"
        onChange={(e) => {
          aceitar(e.target.files)
          e.target.value = ''
        }}
      />
      <button
        type="button"
        className={`dropzone${arrastando ? ' arrastando' : ''}`}
        disabled={ocupado}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setArrastando(true)
        }}
        onDragLeave={() => setArrastando(false)}
        onDrop={(e) => {
          e.preventDefault()
          setArrastando(false)
          aceitar(e.dataTransfer.files)
        }}
      >
        <IconUpload size={20} />
        <span className="dropzone-titulo">Selecionar arquivos</span>
        {!temArquivos && <span className="dropzone-dica">ou arraste o CSV e o GeoJSON</span>}
      </button>

      {temArquivos && (
        <ul className="arquivos">
          {PAPEIS.filter(([papel]) => papel !== 'referencia' || arquivos.referencia).map(([papel, rotulo]) => (
            <Arquivo key={papel} rotulo={rotulo} arquivo={arquivos[papel]} fase={fase} />
          ))}
        </ul>
      )}
      {temArquivos && !arquivos.referencia && (
        <p className="mensagem-nota">Referência (CSV original) opcional: selecione junto para sugerir valores.</p>
      )}

      {ocupado && (
        <div className="progresso-bloco">
          <div
            className={`progresso${fase === 'validacao' ? ' indeterminado' : ''}`}
            role="progressbar"
            aria-label="Progresso da importação"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={fase === 'envio' ? Math.round(progresso * 100) : undefined}
          >
            <span style={fase === 'envio' ? { width: `${Math.round(progresso * 100)}%` } : undefined} />
          </div>
          <span className="progresso-texto">
            {fase === 'envio' ? `Enviando ${Math.round(progresso * 100)}%` : 'Validando no backend…'}
          </span>
        </div>
      )}

      {arquivos.cadastro && arquivos.referencia && !ocupado && (
        <button type="button" className="link" onClick={trocar}>
          Trocar cadastro e referência e reimportar
        </button>
      )}
      {temArquivos && !(arquivos.cadastro && arquivos.lotes) && (
        <p className="mensagem-nota">Falta {arquivos.cadastro ? 'o GeoJSON dos lotes' : 'o CSV do cadastro'}.</p>
      )}
      {erro && (
        <p className="error" role="alert">
          {erro}
        </p>
      )}
      {notas.map((n) => (
        <p key={n} className="mensagem-nota">
          {n}
        </p>
      ))}
      {importacao && !ocupado && !temArquivos && (
        <p className="importacao-info">
          {importacao.arquivo_cadastro} · {importacao.arquivo_lotes}
          {importacao.arquivo_referencia && ` · ${importacao.arquivo_referencia}`}
        </p>
      )}
      {importacao && !ocupado && (
        <p className="importacao-info">Importado em {formatarDataHora(importacao.criada_em)}</p>
      )}
      {avisos.length > 0 && (
        <details className="sinter-avisos">
          <summary>{avisos.length} aviso(s) da importação</summary>
          <ul>
            {avisos.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
