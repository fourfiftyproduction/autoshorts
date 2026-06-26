import { useEffect, useState } from 'react'
import { api } from './api'
import Overview from './Overview'
import Analytics from './Analytics'
import Board from './Board'
import Settings from './Settings'

export default function App() {
  const [items, setItems] = useState([])
  const [channels, setChannels] = useState([])
  const [over, setOver] = useState([])
  const [view, setView] = useState('overview')
  const [activeId, setActiveId] = useState(null)

  const refresh = () =>
    Promise.all([api.items(), api.channels(), api.overview()]).then(([i, c, o]) => {
      setItems(i); setChannels(c); setOver(o)
    }).catch(() => {})

  useEffect(() => {
    refresh()
    const t = setInterval(refresh, 3000)
    return () => clearInterval(t)
  }, [])

  const openChannel = (id) => { setActiveId(id); setView('board') }
  const active = channels.find(c => c.id === activeId) || channels[0]

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="flex items-center gap-4 border-b border-zinc-800 px-6 py-3">
        <h1 className="text-lg font-bold tracking-tight">AutoShorts <span className="text-indigo-400">V3</span></h1>
        <nav className="ml-auto flex gap-2">
          {['overview', 'analytics', 'board', 'settings'].map(v => (
            <button key={v} onClick={() => setView(v)}
              className={`rounded px-3 py-1 text-sm capitalize ${view === v ? 'bg-zinc-700' : 'hover:bg-zinc-800'}`}>
              {v === 'board' && active ? `Board · ${active.slug || active.name}` : v}
            </button>
          ))}
        </nav>
      </header>
      {view === 'overview' && <Overview rows={over} channels={channels} onOpen={openChannel} onChange={refresh} />}
      {view === 'analytics' && <Analytics />}
      {view === 'board' && <Board items={items} channel={active} onChange={refresh} />}
      {view === 'settings' && <Settings />}
    </div>
  )
}
