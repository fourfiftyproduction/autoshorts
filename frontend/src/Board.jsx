import { useState } from 'react'
import { api } from './api'
import Card from './Card'

const COLUMNS = [
  { key: 'queue', label: 'Queue', states: ['idea', 'scripted'] },
  { key: 'script_review', label: 'Skript-Review', states: ['script_review'] },
  { key: 'rendering', label: 'Rendering', states: ['rendering', 'rendered'] },
  { key: 'video_review', label: 'Video-Review', states: ['video_review'] },
  { key: 'publish', label: 'Publish', states: ['publish_approval', 'publishing', 'awaiting_approval'] },
  { key: 'done', label: 'Fertig', states: ['published', 'scheduled'] },
  { key: 'failed', label: 'Fehler', states: ['failed', 'rejected'] },
]

export default function Board({ items, channel, onChange }) {
  const [topic, setTopic] = useState('')
  const [src, setSrc] = useState('')
  const [busy, setBusy] = useState(false)
  const chId = channel?.id

  if (!chId) return <div className="p-6 text-zinc-400">Kein Kanal gewählt — zurück zur Overview.</div>

  const mine = items.filter(i => i.channel_id === chId)

  const addTopic = async () => {
    if (!topic.trim()) return
    await api.createItem({ channel_id: chId, topic })
    setTopic(''); onChange()
  }
  const genIdeas = async () => {
    setBusy(true)
    try { await api.generateIdeas(chId); onChange() } finally { setBusy(false) }
  }
  const ingest = async () => {
    if (!src.trim()) return
    setBusy(true)
    try { await api.ingest(chId, src); setSrc(''); onChange() }
    catch (e) { alert('Ingest fehlgeschlagen: ' + e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="p-4">
      <div className="mb-3 flex items-center gap-2 text-sm">
        <span className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-200">{channel.slug || channel.name}</span>
        <span className="truncate text-zinc-500">{channel.niche}</span>
      </div>
      <div className="mb-3 flex gap-2">
        <input value={topic} onChange={e => setTopic(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && addTopic()}
          placeholder="Video-Thema eingeben..."
          className="w-96 rounded bg-zinc-900 px-3 py-2 text-sm outline-none ring-1 ring-zinc-800 focus:ring-zinc-600" />
        <button onClick={addTopic} className="rounded bg-emerald-700 px-4 py-2 text-sm hover:bg-emerald-600">+ Video</button>
        <button onClick={genIdeas} disabled={busy}
          className="rounded bg-indigo-700 px-4 py-2 text-sm hover:bg-indigo-600 disabled:opacity-50">✨ 5 Ideen generieren</button>
      </div>
      <div className="mb-4 flex gap-2">
        <input value={src} onChange={e => setSrc(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && ingest()}
          placeholder="URL oder Text einfügen → Topic..."
          className="w-96 rounded bg-zinc-900 px-3 py-2 text-sm outline-none ring-1 ring-zinc-800 focus:ring-zinc-600" />
        <button onClick={ingest} disabled={busy}
          className="rounded bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600 disabled:opacity-50">📥 Aus Quelle</button>
      </div>
      <div className="grid grid-cols-7 gap-3">
        {COLUMNS.map(col => {
          const colItems = mine.filter(i => col.states.includes(i.state))
          return (
            <div key={col.key} className="rounded-lg bg-zinc-900/60 p-2">
              <div className="mb-2 flex items-center justify-between px-1">
                <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">{col.label}</span>
                <span className="text-xs text-zinc-500">{colItems.length}</span>
              </div>
              <div className="flex flex-col gap-2">
                {colItems.map(i => <Card key={i.id} item={i} onChange={onChange} />)}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
