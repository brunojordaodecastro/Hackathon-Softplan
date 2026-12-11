import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { GeoJSON, MapContainer, TileLayer, Tooltip, useMap } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import './SinterView.css'
import {
  corrigirImovel,
  explicarPendencia,
  importarSinter,
  listarImoveis,
  perguntarAssistente,
  statusAssistente,
} from './api'

const CHAVE_IMPORTACAO = 'sinter-importacao'
const CENTRO_INICIAL = [-26.25, -49.38] // São Bento do Sul (SC)
const CORES = {
  pendente: '#ef4444',
  alerta: '#f59e0b',
  passou: '#16a34a',
  sem_cadastro: '#94a3b8',
}
const FILTROS = [
  ['todos', 'Todos'],
  ['pendente', 'Com pendência'],
  ['alerta', 'Alerta de mapa'],
  ['passou', 'Passou nas regras testadas'],
]
const PAPEIS = [
  ['cadastro', 'Cadastro (CSV)'],
  ['lotes', 'Lotes (GeoJSON)'],
  ['referencia', 'Referência (CSV original, opcional)'],
]
const NAO_EDITAVEIS = new Set(['inscricao_imobiliaria', 'geolot'])

const extensaoDe = (nome) => nome.split('.').pop().toLowerCase()
const paraLimites = (b) => [
  [b[1], b[0]],
  [b[3], b[2]],
]
const valorLegivel = (v) => (v === null || v === undefined ? 'coluna ausente no arquivo' : v || 'vazio')

// Separa os arquivos escolhidos por papel: .geojson vira lotes; o CSV cujo nome
// sugere "original"/"referência" vira evidência; o outro CSV é o cadastro.
function classificar(files, atual) {
  const novo = { ...atual }
  const csvs = []
  for (const f of files) {
    const ext = extensaoDe(f.name)
    if (ext === 'geojson' || ext === 'json') novo.lotes = f
    // O gabarito é para conferir depois do teste; não entra na importação.
    else if (ext === 'csv' && !/gabarito/i.test(f.name)) csvs.push(f)
  }
  if (csvs.length) {
    const ref = csvs.find((f) => /original|refer/i.test(f.name))
    const cad = csvs.find((f) => f !== ref)
    if (cad) novo.cadastro = cad
    if (ref) novo.referencia = ref
    else if (csvs.length > 1) novo.referencia = csvs[1]
  }
  return novo
}

export default function SinterView({ ativo }) {
  const [arquivos, setArquivos] = useState({ cadastro: null, lotes: null, referencia: null })
  const [importacaoId, setImportacaoId] = useState(() => localStorage.getItem(CHAVE_IMPORTACAO))
  const [dados, setDados] = useState(null)
  const [importando, setImportando] = useState(false)
  const [erro, setErro] = useState('')
  const [avisos, setAvisos] = useState([])
  const [filtro, setFiltro] = useState('todos')
  const [selecionado, setSelecionado] = useState(null)
  const [online, setOnline] = useState(null)
  const inputRef = useRef(null)

  const carregar = useCallback(async (id) => {
    try {
      setDados(await listarImoveis(id))
      setErro('')
    } catch (e) {
      setDados(null)
      setErro(`Não foi possível carregar a importação: ${e.message}`)
    }
  }, [])

  useEffect(() => {
    if (importacaoId) carregar(importacaoId)
  }, [importacaoId, carregar])

  useEffect(() => {
    if (!ativo) return
    statusAssistente()
      .then((r) => setOnline(Boolean(r?.online)))
      .catch(() => setOnline(false))
  }, [ativo])

  async function importar() {
    setImportando(true)
    setErro('')
    try {
      const r = await importarSinter(arquivos)
      localStorage.setItem(CHAVE_IMPORTACAO, r.id)
      setAvisos(r.avisos || [])
      setSelecionado(null)
      setImportacaoId(r.id)
    } catch (e) {
      setErro(`Falha na importação: ${e.message}`)
    } finally {
      setImportando(false)
    }
  }

  const imoveis = useMemo(() => dados?.imoveis || [], [dados])
  const visiveis = filtro === 'todos' ? imoveis : imoveis.filter((i) => i.status === filtro)
  const imovel = imoveis.find((i) => i.identificador === selecionado) || null
  const c = dados?.contadores
  const contagem = (f) => (f === 'todos' ? c?.imoveis : c?.[`status_${f}`]) ?? 0

  function selecionarLote(props) {
    const id = props.imoveis?.[0]
    if (!id) return
    setSelecionado(id)
    const alvo = imoveis.find((i) => i.identificador === id)
    if (alvo && filtro !== 'todos' && alvo.status !== filtro) setFiltro('todos')
  }

  return (
    <div className="sinter">
      <aside className="sinter-col">
        <section className="panel sinter-importacao">
          <h2>Importação</h2>
          <input
            ref={inputRef}
            type="file"
            multiple
            hidden
            accept=".csv,.geojson,.json"
            onChange={(e) => {
              setArquivos((atual) => classificar(Array.from(e.target.files), atual))
              e.target.value = ''
            }}
          />
          <button className="sinter-upload" onClick={() => inputRef.current.click()}>
            <span aria-hidden="true">⬆</span>
            Selecionar arquivos
          </button>
          <ul className="sinter-arquivos">
            {PAPEIS.map(([papel, rotulo]) => (
              <li key={papel} className={arquivos[papel] ? 'ok' : ''}>
                <span className="papel">{rotulo}</span>
                <span className="nome">{arquivos[papel]?.name || '—'}</span>
                {arquivos[papel] && <span className="check">✓</span>}
              </li>
            ))}
          </ul>
          {arquivos.cadastro && arquivos.referencia && (
            <button
              className="link"
              onClick={() =>
                setArquivos((a) => ({ ...a, cadastro: a.referencia, referencia: a.cadastro }))
              }
            >
              Trocar cadastro e referência
            </button>
          )}
          <button
            className="btn"
            onClick={importar}
            disabled={!arquivos.cadastro || !arquivos.lotes || importando}
          >
            {importando ? 'Validando…' : 'Importar e validar'}
          </button>
          {avisos.length > 0 && (
            <details className="sinter-avisos">
              <summary>{avisos.length} aviso(s) da importação</summary>
              <ul>
                {avisos.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </details>
          )}
        </section>

        <section className="panel sinter-lista">
          <header className="panel-header">
            <h2>Imóveis</h2>
            <span className="contador">{c?.imoveis ?? 0}</span>
          </header>
          <select value={filtro} onChange={(e) => setFiltro(e.target.value)}>
            {FILTROS.map(([valor, rotulo]) => (
              <option key={valor} value={valor}>
                {rotulo} ({contagem(valor)})
              </option>
            ))}
          </select>
          <ul>
            {!dados && <li className="empty">Importe o cadastro e os lotes para começar.</li>}
            {dados && visiveis.length === 0 && <li className="empty">Nenhum imóvel neste filtro.</li>}
            {visiveis.map((i) => (
              <li key={i.identificador}>
                <button
                  className={i.identificador === selecionado ? 'ativo' : ''}
                  onClick={() => setSelecionado(i.identificador)}
                >
                  <strong>{i.inscricao_imobiliaria || i.identificador}</strong>
                  <span className={`resumo ${i.status}`}>{i.resumo}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </aside>

      <MapaCadastral dados={dados} imovel={imovel} ativo={ativo} onSelecionar={selecionarLote} />

      <AssistenteRevisao
        key={`${importacaoId}-${selecionado}`}
        importacaoId={importacaoId}
        imovel={imovel}
        online={online}
        onAtualizado={() => carregar(importacaoId)}
      />

      {erro && <p className="error sinter-erro">{erro}</p>}
    </div>
  )
}

// Reenquadra o mapa: na extensão da importação ou no lote selecionado. O mapa fica
// dentro de uma aba escondida, então recalcula o tamanho quando a aba aparece.
function Enquadrar({ ativo, extensao, foco }) {
  const map = useMap()
  const chaveExtensao = extensao ? extensao.join(',') : ''
  const chaveFoco = foco ? foco.join(',') : ''
  useEffect(() => {
    if (!ativo) return
    map.invalidateSize()
    const chave = chaveFoco || chaveExtensao
    if (!chave) return
    const limites = paraLimites(chave.split(',').map(Number))
    map.fitBounds(limites, chaveFoco ? { maxZoom: 18, padding: [90, 90] } : { padding: [30, 30] })
  }, [ativo, chaveExtensao, chaveFoco, map])
  return null
}

function MapaCadastral({ dados, imovel, ativo, onSelecionar }) {
  const selecionar = useRef(onSelecionar)
  useEffect(() => {
    selecionar.current = onSelecionar
  }, [onSelecionar])

  const features = useMemo(() => dados?.mapa?.features || [], [dados])
  const comGeometria = useMemo(
    () => ({ type: 'FeatureCollection', features: features.filter((f) => f.geometry) }),
    [features],
  )
  // Recria a camada quando o status de algum lote muda (o GeoJSON do react-leaflet
  // não reaplica o estilo sozinho).
  const chave = features.map((f) => `${f.properties.geolot}:${f.properties.status}`).join('|')
  const geolot = imovel?.mapa?.tem_geometria ? imovel.geolot : null
  const destaque = geolot ? comGeometria.features.find((f) => f.properties.geolot === geolot) : null
  const c = dados?.contadores

  return (
    <section className="panel sinter-mapa">
      <header className="panel-header">
        <h2>Mapa cadastral</h2>
        <span className="contador">{features.length} lotes</span>
      </header>
      <div className="sinter-canvas">
        <MapContainer center={CENTRO_INICIAL} zoom={13} scrollWheelZoom className="sinter-leaflet">
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <Enquadrar ativo={ativo} extensao={dados?.extensao} foco={imovel?.mapa?.bbox} />
          {comGeometria.features.length > 0 && (
            <GeoJSON
              key={chave}
              data={comGeometria}
              style={(f) => ({
                color: CORES[f.properties.status] || CORES.sem_cadastro,
                fillColor: CORES[f.properties.status] || CORES.sem_cadastro,
                weight: 1.5,
                fillOpacity: 0.3,
              })}
              onEachFeature={(f, layer) => {
                layer.bindTooltip(`${f.properties.geolot}`, { sticky: true })
                layer.on('click', () => selecionar.current(f.properties))
              }}
            />
          )}
          {destaque && (
            <GeoJSON
              key={`destaque-${geolot}-${imovel.status}`}
              data={destaque}
              interactive={false}
              style={{ color: '#b91c1c', fillColor: '#f87171', weight: 3, fillOpacity: 0.6 }}
            >
              <Tooltip permanent direction="top" className="sinter-tooltip">
                <strong>{imovel.inscricao_imobiliaria || imovel.identificador}</strong>
                <br />
                {imovel.resumo}
              </Tooltip>
            </GeoJSON>
          )}
        </MapContainer>
      </div>
      <footer className="sinter-rodape">
        {c ? (
          <>
            {c.imoveis} imóveis · {c.pendencias_cadastrais} pendências cadastrais ·{' '}
            {c.alertas_mapa} {c.alertas_mapa === 1 ? 'alerta' : 'alertas'} de mapa
            {c.avisos > 0 && ` · ${c.avisos} aviso(s)`}
          </>
        ) : (
          'Nenhuma importação carregada'
        )}
        <span className="sinter-legenda">
          {Object.entries({ pendente: 'Pendência', alerta: 'Alerta', passou: 'Passou' }).map(
            ([s, r]) => (
              <span key={s}>
                <i style={{ background: CORES[s] }} /> {r}
              </span>
            ),
          )}
        </span>
      </footer>
    </section>
  )
}

function AssistenteRevisao({ importacaoId, imovel, online, onAtualizado }) {
  const [explicacoes, setExplicacoes] = useState({})
  const [carregando, setCarregando] = useState(null)
  const [aberta, setAberta] = useState(null)
  const [valor, setValor] = useState('')
  const [fonte, setFonte] = useState('')
  const [salvando, setSalvando] = useState(false)
  const [mensagem, setMensagem] = useState('')
  const [erro, setErro] = useState('')
  const [conversa, setConversa] = useState([])
  const [pergunta, setPergunta] = useState('')
  const [perguntando, setPerguntando] = useState(false)
  const fimRef = useRef(null)

  useEffect(() => {
    fimRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [conversa, explicacoes])

  async function comoResolver(p) {
    setCarregando(p.id)
    setErro('')
    setMensagem('')
    try {
      const r = await explicarPendencia({
        importacao_id: importacaoId,
        inscricao: imovel.identificador,
        pendencia_id: p.id,
      })
      setExplicacoes((atual) => ({ ...atual, [p.id]: r }))
      setAberta(p.id)
      setValor(r.valor_sugerido ?? '')
      setFonte(r.fonte_sugestao ?? '')
    } catch (e) {
      setErro(`Falha ao consultar o assistente: ${e.message}`)
    } finally {
      setCarregando(null)
    }
  }

  async function confirmar(p) {
    setSalvando(true)
    setErro('')
    try {
      const r = await corrigirImovel(importacaoId, imovel.identificador, {
        campo: p.campo,
        valor,
        fonte,
      })
      const partes = [
        r.resolvidas.length ? `Resolvida: ${r.resolvidas.join(', ')}.` : 'A pendência continua.',
        r.novas.length ? `Nova pendência: ${r.novas.join(', ')}.` : '',
        `Status: ${r.imovel.status_rotulo}.`,
      ]
      setMensagem(partes.filter(Boolean).join(' '))
      setAberta(null)
      setExplicacoes((atual) => {
        const resto = { ...atual }
        for (const id of r.resolvidas) delete resto[id]
        return resto
      })
      await onAtualizado()
    } catch (e) {
      setErro(`Falha ao registrar a correção: ${e.message}`)
    } finally {
      setSalvando(false)
    }
  }

  async function enviarPergunta(e) {
    e.preventDefault()
    const texto = pergunta.trim()
    if (!texto || perguntando || !importacaoId) return
    setPergunta('')
    setConversa((c) => [...c, { papel: 'usuario', texto }])
    setPerguntando(true)
    try {
      const r = await perguntarAssistente({
        importacao_id: importacaoId,
        inscricao: imovel?.identificador ?? null,
        pergunta: texto,
      })
      setConversa((c) => [...c, { papel: 'assistente', texto: r.answer, fontes: r.context }])
    } catch (err) {
      setConversa((c) => [...c, { papel: 'erro', texto: err.message }])
    } finally {
      setPerguntando(false)
    }
  }

  return (
    <aside className="panel sinter-assistente">
      <header className="sinter-assistente-topo">
        <h2>Assistente de revisão</h2>
        <span className={`sinter-online ${online ? 'sim' : online === false ? 'nao' : ''}`}>
          <i /> Ollama local {online === false && '(fora do ar)'}
        </span>
      </header>

      <div className="sinter-assistente-corpo">
        {!imovel ? (
          <p className="empty">Selecione um imóvel na lista ou clique em um lote no mapa.</p>
        ) : (
          <>
            <div className="sinter-cartao">
              <span aria-hidden="true">🏠</span>
              <div>
                <small>Imóvel selecionado</small>
                <strong>{imovel.inscricao_imobiliaria || imovel.identificador}</strong>
                <small>
                  {imovel.enquadramento
                    ? `${imovel.enquadramento.descricao} → ${imovel.enquadramento.natureza ?? 'sem enquadramento'}`
                    : 'Tipo sem de-para para o Sinter'}{' '}
                  · geolot {imovel.geolot || '—'}
                </small>
              </div>
              <span className={`sinter-status ${imovel.status}`}>{imovel.status_rotulo}</span>
            </div>

            {imovel.pendencias.length === 0 && (
              <div className="sinter-bolha">✓ Passou nas regras testadas.</div>
            )}
            {imovel.nao_verificados?.length > 0 && (
              <p className="hint">
                Não verificados (dependem de fonte complementar):{' '}
                {imovel.nao_verificados.join(', ')}.
              </p>
            )}

            {imovel.pendencias.map((p) => {
              const r = explicacoes[p.id]
              const editavel = p.categoria === 'cadastral' && !NAO_EDITAVEIS.has(p.campo)
              return (
                <div key={p.id} className={`sinter-pendencia ${p.severidade}`}>
                  <div className="sinter-pendencia-topo">
                    <strong>{p.mensagem}</strong>
                    <span className="sinter-severidade">{p.severidade}</span>
                  </div>
                  <dl>
                    <dt>Campo</dt>
                    <dd>
                      {p.rotulo} <code>{p.campo_sinter}</code>
                    </dd>
                    <dt>Valor atual</dt>
                    <dd>{valorLegivel(p.valor_observado)}</dd>
                    <dt>Regra</dt>
                    <dd>{p.regra}</dd>
                  </dl>
                  {!r && (
                    <button
                      className="btn"
                      onClick={() => comoResolver(p)}
                      disabled={carregando !== null}
                    >
                      {carregando === p.id ? 'Consultando…' : 'Como resolver?'}
                    </button>
                  )}

                  {r && (
                    <div className="sinter-explicacao">
                      <div className="sinter-bolha">
                        <span aria-hidden="true">🤖</span>
                        <p>{r.explicacao}</p>
                      </div>
                      <div className="sinter-bolha">
                        <span aria-hidden="true">➜</span>
                        <p>{r.proxima_acao}</p>
                      </div>
                      {r.valor_sugerido !== null && (
                        <p className="hint">
                          Evidência: <strong>{r.valor_sugerido}</strong> ({r.fonte_sugestao})
                        </p>
                      )}
                      {r.dado_a_confirmar && (
                        <p className="hint">Dado a confirmar: {r.dado_a_confirmar}</p>
                      )}
                      <p className="sinter-fonte">
                        Fonte:{' '}
                        {r.fonte.url ? (
                          <a href={r.fonte.url} target="_blank" rel="noreferrer">
                            {r.fonte.titulo}
                          </a>
                        ) : (
                          r.fonte.titulo
                        )}
                      </p>
                      {r.warnings?.length > 0 && <p className="hint">{r.warnings.join(' ')}</p>}
                    </div>
                  )}

                  {r && editavel && aberta === p.id && (
                    <div className="sinter-correcao">
                      <label>
                        {p.rotulo} conferido
                        <input
                          value={valor}
                          onChange={(e) => setValor(e.target.value)}
                          placeholder={p.campo === 'cep' ? '00000000' : 'Valor conferido'}
                        />
                      </label>
                      <label>
                        Fonte do valor
                        <input
                          value={fonte}
                          onChange={(e) => setFonte(e.target.value)}
                          placeholder="Documento, ficha ou arquivo de referência"
                        />
                      </label>
                      <button
                        className="btn"
                        onClick={() => confirmar(p)}
                        disabled={salvando || !fonte.trim()}
                      >
                        {salvando ? 'Revalidando…' : 'Confirmar e revalidar'}
                      </button>
                    </div>
                  )}
                  {r && editavel && aberta !== p.id && (
                    <button className="link" onClick={() => setAberta(p.id)}>
                      Corrigir este campo
                    </button>
                  )}
                </div>
              )
            })}

            {mensagem && <p className="sinter-ok">{mensagem}</p>}
            {erro && <p className="error">{erro}</p>}

            {imovel.correcoes.length > 0 && (
              <div className="sinter-historico">
                <h3>Histórico de correções</h3>
                <ul>
                  {imovel.correcoes.map((h) => (
                    <li key={h.id}>
                      <strong>{h.campo}</strong>: {valorLegivel(h.valor_anterior)} →{' '}
                      {h.valor_novo || 'vazio'}
                      <small>
                        Fonte: {h.fonte} · {new Date(h.criada_em).toLocaleString('pt-BR')} ·{' '}
                        {h.status_antes} → {h.status_depois}
                      </small>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}

        {conversa.map((m, i) => (
          <div key={i} className={`sinter-msg ${m.papel}`}>
            <p>{m.texto}</p>
            {m.fontes?.length > 0 && (
              <details>
                <summary>Fontes ({m.fontes.length})</summary>
                <ul>
                  {m.fontes.map((f) => (
                    <li key={f.rotulo}>
                      <strong>[{f.rotulo}]</strong> {f.source}: {f.text}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        ))}
        {perguntando && <p className="muted">Consultando a legislação e os documentos…</p>}
        <div ref={fimRef} />
      </div>

      <form className="composer" onSubmit={enviarPergunta}>
        <input
          value={pergunta}
          onChange={(e) => setPergunta(e.target.value)}
          placeholder={
            importacaoId ? 'Pergunte sobre este imóvel (tema jurídico)' : 'Importe os arquivos primeiro'
          }
          disabled={!importacaoId || perguntando}
          maxLength={1000}
        />
        <button className="btn" type="submit" disabled={!pergunta.trim() || perguntando}>
          ➤
        </button>
      </form>
    </aside>
  )
}
