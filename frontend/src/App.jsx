import { useState } from 'react'
import Documents from './Documents'
import Chat from './Chat'
import SinterView from './SinterView'
import './App.css'

const ABAS = [
  { id: 'documents', rotulo: 'Documentos' },
  { id: 'chat', rotulo: 'Chatbot' },
  { id: 'map', rotulo: 'Mapa' },
]

export default function App() {
  const [tab, setTab] = useState('documents')
  const [infoSinter, setInfoSinter] = useState('')
  const subtitulo =
    tab === 'map' && infoSinter ? infoSinter : 'Documentos, chat e pré-validação Sinter'

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">◆</div>
          <div className="brand-text">
            <h1>Base de Conhecimento</h1>
            <p>{subtitulo}</p>
          </div>
        </div>

        <nav className="nav">
          {ABAS.map((aba) => (
            <button
              key={aba.id}
              className={tab === aba.id ? 'active' : ''}
              onClick={() => setTab(aba.id)}
            >
              {aba.rotulo}
            </button>
          ))}
        </nav>
      </header>

      <main className={`content${tab === 'map' ? ' content-full' : ''}`}>
        {/* As abas ficam montadas para não perder estado ao trocar */}
        <div hidden={tab !== 'documents'}>
          <Documents />
        </div>
        <div hidden={tab !== 'chat'}>
          <Chat />
        </div>
        <div hidden={tab !== 'map'}>
          <SinterView ativo={tab === 'map'} onInfo={setInfoSinter} />
        </div>
      </main>
    </div>
  )
}
