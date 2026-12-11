import { useEffect, useRef, useState } from 'react'
import { rotuloImovel } from '../format'
import { StatusIcon } from '../icons'

const FILTROS = [
  { valor: 'pendente', rotulo: 'Com pendência', teste: (i) => i.status === 'pendente' },
  { valor: 'alerta', rotulo: 'Alerta de mapa', teste: (i) => i.status === 'alerta' },
  { valor: 'passou', rotulo: 'Passou nas regras testadas', teste: (i) => i.status === 'passou' },
  { valor: 'todos', rotulo: 'Todos', teste: () => true },
]

// O pai monta a lista com key = id da importação, então o filtro inicial
// é escolhido de novo a cada importação.
export default function ListaImoveis({ imoveis, contadores, selecionado, onSelecionar }) {
  const [filtro, setFiltro] = useState(() =>
    imoveis.some((i) => i.status === 'pendente') ? 'pendente' : 'todos',
  )
  const refs = useRef(new Map())
  const { teste } = FILTROS.find((f) => f.valor === filtro)
  // O imóvel em revisão continua visível mesmo que deixe de casar com o filtro.
  const visiveis = imoveis.filter((i) => teste(i) || i.identificador === selecionado)
  const contagem = (f) => (f === 'todos' ? contadores?.imoveis : contadores?.[`status_${f}`]) ?? 0

  useEffect(() => {
    if (selecionado) refs.current.get(selecionado)?.scrollIntoView({ block: 'nearest' })
  }, [selecionado])

  return (
    <section className="panel sinter-lista" aria-labelledby="titulo-imoveis">
      <header className="panel-header">
        <h2 id="titulo-imoveis">Imóveis</h2>
        {contadores && <span className="contador">{contadores.imoveis}</span>}
      </header>
      {imoveis.length > 0 && (
        <select aria-label="Filtrar imóveis" value={filtro} onChange={(e) => setFiltro(e.target.value)}>
          {FILTROS.map((f) => (
            <option key={f.valor} value={f.valor}>
              {f.rotulo} ({contagem(f.valor)})
            </option>
          ))}
        </select>
      )}
      {imoveis.length === 0 ? (
        <p className="empty">Importe o cadastro e os lotes para ver os imóveis.</p>
      ) : visiveis.length === 0 ? (
        <p className="empty">Nenhum imóvel neste filtro.</p>
      ) : (
        <ul>
          {visiveis.map((i) => {
            const ativo = i.identificador === selecionado
            return (
              <li key={i.identificador}>
                <button
                  type="button"
                  className={ativo ? 'ativo' : ''}
                  aria-current={ativo ? 'true' : undefined}
                  ref={(el) => {
                    if (el) refs.current.set(i.identificador, el)
                    else refs.current.delete(i.identificador)
                  }}
                  onClick={() => onSelecionar(i.identificador)}
                >
                  <span className="item-texto">
                    <strong>{rotuloImovel(i)}</strong>
                    <span className={`resumo ${i.status}`}>{i.resumo}</span>
                  </span>
                  <StatusIcon status={i.status} />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
