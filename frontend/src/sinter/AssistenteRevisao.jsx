import { useEffect, useRef, useState } from 'react'
import { corrigirImovel, explicarPendencia, perguntarAssistente } from '../api'
import { STATUS, formatarDataHora, rotuloImovel, valorLegivel } from '../format'
import { IconBot, IconHome, IconSend } from '../icons'

const NAO_EDITAVEIS = new Set(['inscricao_imobiliaria', 'geolot'])
// Regras "fica sem preenchimento": a correção é retirar o valor, não digitar outro.
const REGRAS_REMOVER = new Set(['TERR-002', 'TERR-003', 'TERR-004'])

let ultimoId = 0
const novoId = () => ++ultimoId
const sem = (obj, chave) => {
  const copia = { ...obj }
  delete copia[chave]
  return copia
}

function tipoCorrecao(p) {
  if (p.categoria !== 'cadastral' || NAO_EDITAVEIS.has(p.campo)) return null
  return REGRAS_REMOVER.has(p.id) ? 'remover' : 'valor'
}

function Bot({ titulo, tom, children }) {
  return (
    <div className={`msg bot${tom ? ` ${tom}` : ''}`}>
      <span className="avatar-bot" aria-hidden="true">
        <IconBot size={18} />
      </span>
      <div className="balao">
        {titulo && <span className="balao-titulo">{titulo}</span>}
        {children}
      </div>
    </div>
  )
}

function Usuario({ children }) {
  return (
    <div className="msg usuario">
      <div className="balao">{children}</div>
    </div>
  )
}

function Fonte({ fonte }) {
  if (!fonte) return null
  return (
    <p className="fonte">
      Fonte:{' '}
      {fonte.url ? (
        <a href={fonte.url} target="_blank" rel="noreferrer">
          {fonte.titulo}
        </a>
      ) : (
        fonte.titulo
      )}
    </p>
  )
}

function CartaoImovel({ imovel, unidades, onEscolher }) {
  const status = STATUS[imovel.status]
  const enq = imovel.enquadramento
  return (
    <div className="cartao-imovel">
      <span className="cartao-icone" aria-hidden="true">
        <IconHome size={20} />
      </span>
      <div className="cartao-texto">
        <span className="cartao-rotulo">Imóvel selecionado</span>
        <strong className="cartao-inscricao">{rotuloImovel(imovel)}</strong>
        <span className="cartao-meta">
          <span>Lote {imovel.geolot || 'sem geolot'}</span>
          <span className={`tag ${status.tom}`}>{status.rotulo}</span>
        </span>
        <span className="cartao-meta">
          {enq?.natureza
            ? `${enq.natureza === 'predial' ? 'Predial' : 'Territorial'} · tipoImovel ${enq.tipo_imovel_sinter}`
            : 'Tipo sem enquadramento no Sinter'}
        </span>
        {unidades.length > 1 && (
          <div className="cartao-escolha" role="group" aria-label="Inscrições neste lote">
            <span>{unidades.length} inscrições neste lote:</span>
            {unidades.map((u) => (
              <button
                key={u.identificador}
                type="button"
                className={`chip${u.identificador === imovel.identificador ? ' ativo' : ''}`}
                aria-pressed={u.identificador === imovel.identificador}
                onClick={() => onEscolher(u.identificador)}
              >
                {rotuloImovel(u)}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// Diagnóstico do validador: aparece na hora, sem esperar o modelo.
function Diagnostico({ p, rascunho, onRascunho, salvando, erro, onConfirmar, onExplicar, explicando }) {
  const tipo = tipoCorrecao(p)
  const idCampo = `correcao-${p.id}`
  const fonteOk = rascunho.fonte?.trim()
  return (
    <div className={`diagnostico ${p.severidade}`}>
      <Bot titulo={`${p.regra} · ${p.severidade}`}>{p.mensagem}</Bot>
      <dl className="detalhe-campo">
        <div>
          <dt>Campo:</dt>
          <dd>
            {p.rotulo} <code>{p.campo_sinter}</code>
          </dd>
        </div>
        <div>
          <dt>Valor atual:</dt>
          <dd>{valorLegivel(p.valor_observado)}</dd>
        </div>
      </dl>
      <Bot>{p.acao}</Bot>
      <Fonte fonte={p.fonte} />
      {onExplicar && (
        <button type="button" className="link" onClick={onExplicar} disabled={explicando}>
          {explicando ? 'Consultando…' : 'Como resolver?'}
        </button>
      )}

      {tipo === 'valor' && (
        <form
          className="correcao"
          onSubmit={(e) => {
            e.preventDefault()
            if (rascunho.valor?.trim() && fonteOk) onConfirmar(rascunho.valor.trim())
          }}
        >
          <label htmlFor={idCampo}>Valor conferido ({p.rotulo.toLowerCase()})</label>
          <input
            id={idCampo}
            value={rascunho.valor ?? ''}
            onChange={(e) => onRascunho({ ...rascunho, valor: e.target.value })}
            placeholder={p.campo === 'cep' ? '00000000' : 'Valor conferido'}
            inputMode={p.campo === 'cep' ? 'numeric' : undefined}
            autoComplete="off"
            disabled={salvando}
          />
          <label htmlFor={`${idCampo}-fonte`}>Fonte do valor</label>
          <input
            id={`${idCampo}-fonte`}
            value={rascunho.fonte ?? ''}
            onChange={(e) => onRascunho({ ...rascunho, fonte: e.target.value })}
            placeholder="Documento, ficha ou arquivo de referência"
            autoComplete="off"
            disabled={salvando}
          />
          <button type="submit" className="btn" disabled={salvando || !rascunho.valor?.trim() || !fonteOk}>
            {salvando ? 'Revalidando…' : 'Confirmar e revalidar'}
          </button>
        </form>
      )}
      {tipo === 'remover' && (
        <form
          className="correcao"
          onSubmit={(e) => {
            e.preventDefault()
            if (fonteOk) onConfirmar('')
          }}
        >
          <p className="correcao-texto">Correção pela regra: retirar o valor de {p.rotulo.toLowerCase()}.</p>
          <label htmlFor={`${idCampo}-fonte`}>Fonte da conferência</label>
          <input
            id={`${idCampo}-fonte`}
            value={rascunho.fonte ?? ''}
            onChange={(e) => onRascunho({ ...rascunho, fonte: e.target.value })}
            placeholder="Documento ou ficha conferida"
            autoComplete="off"
            disabled={salvando}
          />
          <button type="submit" className="btn" disabled={salvando || !fonteOk}>
            {salvando ? 'Revalidando…' : 'Retirar valor e revalidar'}
          </button>
        </form>
      )}
      {erro && (
        <p className="error" role="alert">
          {erro}
        </p>
      )}
    </div>
  )
}

function Mensagem({ m, onRepetir }) {
  if (m.tipo === 'pergunta') return <Usuario>{m.texto}</Usuario>
  if (m.tipo === 'correcao') {
    return (
      <>
        <Usuario>{m.depois === '' ? `${m.rotulo}: valor retirado` : `${m.rotulo}: ${m.depois}`}</Usuario>
        <Bot titulo="Revalidação">
          {m.status === 'passou' ? (
            <span className="tag ok">Passou nas regras testadas</span>
          ) : m.resolvidas.length ? (
            <>Resolvida: {m.resolvidas.join(', ')}. O imóvel segue com outras pendências.</>
          ) : (
            <>A pendência continua.</>
          )}
          {m.novas.length > 0 && <span className="balao-nota">Nova pendência: {m.novas.join(', ')}</span>}
          <span className="balao-nota">
            {m.rotulo}: {valorLegivel(m.antes)} → {valorLegivel(m.depois)} · Fonte: {m.fonte}
          </span>
        </Bot>
      </>
    )
  }
  const titulo = m.tipo === 'explicacao' ? `Explicação · ${m.rotulo}` : 'Resposta'
  if (m.estado === 'carregando') {
    return (
      <Bot titulo={titulo}>
        <span className="digitando" aria-hidden="true">
          <span />
          <span />
          <span />
        </span>
        <span className="balao-nota">Consultando o Ollama…</span>
      </Bot>
    )
  }
  if (m.estado === 'erro') {
    return (
      <Bot titulo={titulo} tom="aviso">
        Assistente local indisponível: {m.texto}. A revisão continua com a orientação acima.
        {m.tipo === 'explicacao' && (
          <button type="button" className="link" onClick={onRepetir}>
            Tentar de novo
          </button>
        )}
      </Bot>
    )
  }
  return (
    <Bot titulo={titulo}>
      {m.texto}
      {m.proxima && <span className="balao-acao">➜ {m.proxima}</span>}
      {m.sugerido != null && (
        <span className="balao-nota">
          Evidência: <strong>{m.sugerido}</strong> ({m.fonteSugestao})
        </span>
      )}
      {m.confirmar && <span className="balao-nota">Dado a confirmar: {m.confirmar}</span>}
      {m.fontes?.length > 0 && (
        <details className="balao-fontes">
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
      {m.avisos?.length > 0 && <span className="balao-nota">{m.avisos.join(' ')}</span>}
      <span className="balao-nota">Gerado por {m.modelo || 'texto da regra'} no Ollama local</span>
    </Bot>
  )
}

export default function AssistenteRevisao({
  importacaoId,
  imovel,
  unidades,
  onEscolher,
  onCorrigido,
  status,
  onVerificar,
}) {
  const [conversas, setConversas] = useState({}) // mensagens por imóvel: "<importação>|<identificador>"
  const [rascunhos, setRascunhos] = useState({}) // { valor, fonte } por pendência
  const [salvando, setSalvando] = useState({})
  const [erros, setErros] = useState({})
  const [pergunta, setPergunta] = useState('')
  const pedidos = useRef(new Set())
  const corpoRef = useRef(null)
  const rolarParaFim = useRef(false)

  const chave = imovel && importacaoId ? `${importacaoId}|${imovel.identificador}` : null
  const conversa = (chave && conversas[chave]) || []
  const pendencias = imovel?.pendencias ?? []
  const assinatura = pendencias.map((p) => `${p.id}=${p.valor_observado ?? ''}`).join(';')

  // Cada resposta vai para a conversa do imóvel que a pediu: uma resposta
  // atrasada nunca aparece no imóvel selecionado depois.
  const anexar = (k, m) => setConversas((c) => ({ ...c, [k]: [...(c[k] ?? []), m] }))
  const atualizar = (k, id, patch) =>
    setConversas((c) => ({ ...c, [k]: (c[k] ?? []).map((m) => (m.id === id ? { ...m, ...patch } : m)) }))

  function explicar(k, identificador, p, id) {
    explicarPendencia({ importacao_id: importacaoId, inscricao: identificador, pendencia_id: p.id })
      .then((r) => {
        atualizar(k, id, {
          estado: 'pronto',
          texto: r.explicacao,
          proxima: r.proxima_acao,
          sugerido: r.valor_sugerido,
          fonteSugestao: r.fonte_sugestao,
          confirmar: r.dado_a_confirmar,
          fontes: r.context,
          avisos: r.warnings,
          modelo: r.model,
        })
        // A evidência preenche o formulário, mas só se o servidor ainda não digitou nada.
        if (r.valor_sugerido != null) {
          const tag = `${k}|${p.id}`
          setRascunhos((d) =>
            d[tag]?.valor || d[tag]?.fonte
              ? d
              : { ...d, [tag]: { valor: r.valor_sugerido, fonte: r.fonte_sugestao ?? '' } },
          )
        }
      })
      .catch((e) => atualizar(k, id, { estado: 'erro', texto: e.message }))
  }

  function pedirExplicacao(p) {
    if (!chave) return
    const id = novoId()
    anexar(chave, { id, tipo: 'explicacao', pid: p.id, rotulo: p.mensagem, estado: 'carregando' })
    explicar(chave, imovel.identificador, p, id)
  }

  // Um clique basta: ao selecionar o imóvel, as explicações das pendências
  // (erros e alertas) são pedidas. Avisos ficam no botão "Como resolver?".
  useEffect(() => {
    if (!chave || status.online === false) return
    for (const p of pendencias) {
      if (p.severidade === 'aviso') continue
      const tag = `${chave}|${p.id}|${p.valor_observado ?? ''}`
      if (pedidos.current.has(tag)) continue
      pedidos.current.add(tag)
      pedirExplicacao(p)
    }
    // Só reage à troca de imóvel ou de pendências, não a cada render.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [chave, assinatura, status.online])

  useEffect(() => {
    if (corpoRef.current) corpoRef.current.scrollTop = 0
  }, [chave])

  useEffect(() => {
    if (rolarParaFim.current && corpoRef.current) {
      corpoRef.current.scrollTop = corpoRef.current.scrollHeight
      rolarParaFim.current = false
    }
  }, [conversa.length])

  function repetir(m) {
    const p = pendencias.find((x) => x.id === m.pid)
    if (!p) return
    atualizar(chave, m.id, { estado: 'carregando' })
    explicar(chave, imovel.identificador, p, m.id)
  }

  async function confirmar(p, valor) {
    const k = chave
    const tag = `${k}|${p.id}`
    const fonte = (rascunhos[tag]?.fonte ?? '').trim()
    setSalvando((s) => ({ ...s, [tag]: true }))
    setErros((e) => sem(e, tag))
    try {
      const r = await corrigirImovel(importacaoId, imovel.identificador, { campo: p.campo, valor, fonte })
      rolarParaFim.current = true
      anexar(k, {
        id: novoId(),
        tipo: 'correcao',
        rotulo: p.rotulo,
        antes: r.correcao.valor_anterior,
        depois: r.correcao.valor_novo,
        fonte: r.correcao.fonte,
        resolvidas: r.resolvidas,
        novas: r.novas,
        status: r.imovel.status,
      })
      setRascunhos((d) => sem(d, tag))
      await onCorrigido()
    } catch (e) {
      setErros((er) => ({ ...er, [tag]: `Não foi possível confirmar: ${e.message}` }))
    } finally {
      setSalvando((s) => sem(s, tag))
    }
  }

  async function perguntar(e) {
    e.preventDefault()
    const texto = pergunta.trim()
    if (!texto || !chave) return
    const k = chave
    const id = novoId()
    setPergunta('')
    rolarParaFim.current = true
    anexar(k, { id: novoId(), tipo: 'pergunta', texto })
    anexar(k, { id, tipo: 'resposta', estado: 'carregando' })
    try {
      const r = await perguntarAssistente({ importacao_id: importacaoId, inscricao: imovel.identificador, pergunta: texto })
      atualizar(k, id, { estado: 'pronto', texto: r.answer, fontes: r.context, avisos: r.warnings, modelo: r.model })
    } catch (err) {
      atualizar(k, id, { estado: 'erro', texto: err.message })
    }
  }

  // "hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M" -> "OLMoE-1B-7B-0125-Instruct"
  const modeloCurto = status.modelo.split('/').pop().split(':')[0].replace(/-GGUF$/i, '')
  const textoStatus = status.online
    ? `Ollama local${modeloCurto ? ` · ${modeloCurto}` : ''}`
    : status.online === false
      ? 'Ollama indisponível · revisão manual'
      : 'Verificando o Ollama…'
  const explicando = (pid) => conversa.some((m) => m.pid === pid && m.estado === 'carregando')
  const mostrarAvisoOffline =
    status.online === false && pendencias.length > 0 && !conversa.some((m) => m.tipo === 'explicacao')

  return (
    <aside className="panel sinter-assistente" aria-labelledby="titulo-assistente">
      <header className="assistente-cabecalho">
        <h2 id="titulo-assistente">Assistente de revisão</h2>
        <p className={`status-ollama${status.online ? ' on' : status.online === false ? ' off' : ''}`}>
          <span className="ponto" aria-hidden="true" />
          <span className="status-texto" title={status.modelo}>
            {textoStatus}
          </span>
        </p>
      </header>

      <div className="assistente-corpo" ref={corpoRef}>
        {!imovel ? (
          <div className="assistente-vazio">
            <IconBot size={28} />
            <p>Selecione um imóvel no mapa ou na lista</p>
          </div>
        ) : (
          <>
            <CartaoImovel imovel={imovel} unidades={unidades} onEscolher={onEscolher} />
            {pendencias.length === 0 && (
              <Bot>
                Este imóvel passou nas regras testadas. <span className="tag ok">Sem pendência</span>
              </Bot>
            )}
            {imovel.nao_verificados?.length > 0 && (
              <p className="hint">
                Não verificados (dependem de fonte complementar): {imovel.nao_verificados.join(', ')}.
              </p>
            )}
            {pendencias.map((p) => {
              const tag = `${chave}|${p.id}`
              const jaPediu = conversa.some((m) => m.pid === p.id)
              return (
                <Diagnostico
                  key={p.id}
                  p={p}
                  rascunho={rascunhos[tag] ?? {}}
                  onRascunho={(v) => setRascunhos((d) => ({ ...d, [tag]: v }))}
                  salvando={Boolean(salvando[tag])}
                  erro={erros[tag]}
                  onConfirmar={(valor) => confirmar(p, valor)}
                  onExplicar={!jaPediu && status.online !== false ? () => pedirExplicacao(p) : null}
                  explicando={explicando(p.id)}
                />
              )
            })}
            {mostrarAvisoOffline && (
              <Bot tom="aviso">
                Assistente local indisponível. A revisão manual continua com a orientação acima.
                <button type="button" className="link" onClick={onVerificar}>
                  Verificar de novo
                </button>
              </Bot>
            )}
            <div className="conversa" aria-live="polite">
              {conversa.map((m) => (
                <Mensagem key={m.id} m={m} onRepetir={() => repetir(m)} />
              ))}
            </div>
            {imovel.correcoes.length > 0 && (
              <div className="sinter-historico">
                <h3>Histórico de correções</h3>
                <ul>
                  {imovel.correcoes.map((h) => (
                    <li key={h.id}>
                      <strong>{h.campo}</strong>: {valorLegivel(h.valor_anterior)} → {valorLegivel(h.valor_novo)}
                      <small>
                        Fonte: {h.fonte} · {formatarDataHora(h.criada_em)} · {STATUS[h.status_antes]?.rotulo} →{' '}
                        {STATUS[h.status_depois]?.rotulo}
                      </small>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </div>

      <form className="composer" onSubmit={perguntar}>
        <input
          value={pergunta}
          onChange={(e) => setPergunta(e.target.value)}
          placeholder={imovel ? 'Pergunte sobre este imóvel (tema jurídico)' : 'Selecione um imóvel no mapa ou na lista'}
          aria-label="Pergunte sobre este imóvel"
          maxLength={1000}
          disabled={!imovel}
        />
        <button type="submit" className="btn-icone" aria-label="Enviar pergunta" disabled={!imovel || !pergunta.trim()}>
          <IconSend size={18} />
        </button>
      </form>
    </aside>
  )
}
