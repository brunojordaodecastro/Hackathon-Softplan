import { useEffect, useRef, useState } from 'react'
import { propertyLabel } from './format'
import { StatusIcon } from './icons'

const FILTERS = [
  { value: 'pendencia', label: 'Com pendência', test: (p) => p.status !== 'ok' },
  { value: 'todos', label: 'Todos', test: () => true },
  { value: 'ok', label: 'Passou nas regras testadas', test: (p) => p.status === 'ok' },
]

// O App monta a lista com key = id da importação, então o filtro inicial
// é escolhido de novo a cada importação.
export default function PropertyList({ properties, total, selectedKey, onSelect }) {
  const [filter, setFilter] = useState(() =>
    properties.some((p) => p.status !== 'ok') ? 'pendencia' : 'todos',
  )
  const itemRefs = useRef(new Map())
  const { test } = FILTERS.find((f) => f.value === filter)
  // O imóvel em revisão continua visível mesmo que deixe de casar com o filtro.
  const visible = properties.filter((p) => test(p) || p.chave === selectedKey)

  useEffect(() => {
    if (selectedKey) itemRefs.current.get(selectedKey)?.scrollIntoView({ block: 'nearest' })
  }, [selectedKey])

  return (
    <section className="lista" aria-labelledby="titulo-imoveis">
      <div className="lista-cabecalho">
        <h2 id="titulo-imoveis" className="secao-titulo">
          Imóveis
        </h2>
        {total != null && <span className="tag">{total}</span>}
      </div>

      {properties.length > 0 && (
        <select
          className="lista-filtro"
          aria-label="Filtrar imóveis"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          {FILTERS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </select>
      )}

      {properties.length === 0 ? (
        <p className="lista-vazia">Importe os arquivos para ver os imóveis.</p>
      ) : visible.length === 0 ? (
        <p className="lista-vazia">Nenhum imóvel neste filtro.</p>
      ) : (
        <ul className="lista-itens">
          {visible.map((p) => {
            const selected = p.chave === selectedKey
            return (
              <li key={p.chave}>
                <button
                  type="button"
                  className={`item${selected ? ' selecionado' : ''}`}
                  aria-current={selected ? 'true' : undefined}
                  ref={(el) => {
                    if (el) itemRefs.current.set(p.chave, el)
                    else itemRefs.current.delete(p.chave)
                  }}
                  onClick={() => onSelect(p.chave)}
                >
                  <span className="item-texto">
                    <span className="item-inscricao">{propertyLabel(p)}</span>
                    <span className="item-resumo">{p.resumo}</span>
                  </span>
                  <StatusIcon status={p.status} />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
