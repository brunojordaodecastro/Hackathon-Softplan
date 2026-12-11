import { useState } from 'react'
import Documents from './Documents'
import Chat from './Chat'
import MapView from './MapView'
import './App.css'

export default function App() {
  const [tab, setTab] = useState('documents')

  return (
    <div className="shell">
      <aside className="sidebar">
        <header className="brand">
          <div className="brand-mark">◆</div>
          <div className="brand-text">
            <h1>Base de Conhecimento</h1>
            <p>Documentos e chat com seus dados</p>
          </div>
        </header>

        <nav className="nav">
          <button
            className={tab === 'documents' ? 'active' : ''}
            onClick={() => setTab('documents')}
          >
            <span className="nav-icon">📄</span> Documentos
          </button>
          <button className={tab === 'chat' ? 'active' : ''} onClick={() => setTab('chat')}>
            <span className="nav-icon">💬</span> Chatbot
          </button>
          <button className={tab === 'map' ? 'active' : ''} onClick={() => setTab('map')}>
            <span className="nav-icon">🗺️</span> Mapa
          </button>
        </nav>
      </aside>

      <main className="content">
        {/* Chat fica montado para não perder estado ao trocar de aba */}
        <div hidden={tab !== 'documents'}>
          <Documents />
        </div>
        <div hidden={tab !== 'chat'}>
          <Chat />
        </div>
        <div hidden={tab !== 'map'}>
          <MapView />
        </div>
      </main>
    </div>
  )
}
