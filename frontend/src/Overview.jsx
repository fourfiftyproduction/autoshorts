import { useState } from 'react'
import { api } from './api'

// Pipeline-Stufen, zu Gruppen verdichtet fuer die Kachel-Mini-Uebersicht.
const STAGES = [
  { key: 'queue', label: 'Queue', states: ['idea', 'scripted'] },
  { key: 'review', label: 'Review', states: ['script_review', 'video_review', 'publish_approval', 'awaiting_approval'] },
  { key: 'render', label: 'Render', states: ['rendering', 'rendered', 'publishing'] },
  { key: 'live', label: 'Live', states: ['published', 'scheduled'] },
  { key: 'failed', label: 'Fehler', states: ['failed', 'rejected', 'expired'] },
]

const fmt = (iso) => {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('de-DE',
      { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
  } catch { return iso }
}

function ChannelEdit({ raw, onSaved, onCancel }) {
  const cfg = (() => { try { return JSON.parse(raw.config_json || '{}') } catch { return {} } })()
  const [name, setName] = useState(raw.name || '')
  const [niche, setNiche] = useState(raw.niche || '')
  const [voice, setVoice] = useState(raw.voice_name || '')
  const [slots, setSlots] = useState((cfg.publish_slots || []).join(','))
  const [dailyOn, setDailyOn] = useState(!!cfg.daily_enabled)
  const [dailyCount, setDailyCount] = useState(cfg.daily_count ?? 3)
  const [busy, setBusy] = useState(false)

  const inp = 'w-full rounded bg-zinc-950 px-2 py-1 text-sm text-zinc-100 ring-1 ring-zinc-700 outline-none focus:ring-zinc-500'

  const save = async () => {
    setBusy(true)
    const publish_slots = slots.split(',').map(x => parseInt(x.trim(), 10)).filter(n => !isNaN(n))
    try {
      await api.patchChannel(raw.id, {
        name, niche, voice_name: voice,
        config: { publish_slots, daily_enabled: dailyOn, daily_count: Number(dailyCount) || 0 },
      })
      onSaved()
    } catch (e) { alert('Speichern fehlgeschlagen: ' + e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="mt-3 flex flex-col gap-2 border-t border-zinc-800 pt-3">
      <label className="text-xs text-zinc-500">Name<input className={inp} value={name} onChange={e => setName(e.target.value)} /></label>
      <label className="text-xs text-zinc-500">Niche<textarea className={inp} rows={2} value={niche} onChange={e => setNiche(e.target.value)} /></label>
      <label className="text-xs text-zinc-500">Voice<input className={inp} value={voice} onChange={e => setVoice(e.target.value)} /></label>
      <label className="text-xs text-zinc-500">Publish-Slots (Stunden, csv)<input className={inp} value={slots} onChange={e => setSlots(e.target.value)} placeholder="12,17,20" /></label>
      <div className="flex items-center gap-3 pt-1">
        <label className="flex items-center gap-1.5 text-xs text-zinc-400">
          <input type="checkbox" checked={dailyOn} onChange={e => setDailyOn(e.target.checked)} /> Daily
        </label>
        <label className="flex items-center gap-1.5 text-xs text-zinc-400">
          ×<input type="number" min="0" className="w-14 rounded bg-zinc-950 px-2 py-1 ring-1 ring-zinc-700"
            value={dailyCount} onChange={e => setDailyCount(e.target.value)} />
        </label>
      </div>
      <div className="flex gap-2 pt-1">
        <button disabled={busy} onClick={save} className="rounded bg-emerald-700 px-3 py-1 text-xs hover:bg-emerald-600 disabled:opacity-50">Speichern</button>
        <button onClick={onCancel} className="rounded bg-zinc-700 px-3 py-1 text-xs hover:bg-zinc-600">Abbrechen</button>
      </div>
    </div>
  )
}

function Tile({ row, raw, onOpen, onChange }) {
  const [edit, setEdit] = useState(false)
  const [busy, setBusy] = useState(false)
  const sc = row.state_counts || {}
  const stageCount = (states) => states.reduce((n, s) => n + (sc[s] || 0), 0)

  const gen = async () => {
    setBusy(true)
    try { await api.generateIdeas(row.id); onChange() }
    catch (e) { alert('Ideen fehlgeschlagen: ' + e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="flex flex-col rounded-xl bg-zinc-900/70 p-4 ring-1 ring-zinc-800">
      <div className="flex items-center gap-2">
        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${row.health === 'warn' ? 'bg-amber-400' : 'bg-emerald-500'}`}
          title={row.health === 'warn' ? `${row.failed} Fehler` : 'ok'} />
        <h3 className="truncate font-semibold">{row.name}</h3>
        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-zinc-400">{row.slug || '—'}</span>
        <span className="ml-auto shrink-0 text-xs text-zinc-500">{row.daily_enabled ? `Daily ×${row.daily_count}` : 'manuell'}</span>
      </div>
      <p className="mt-1 line-clamp-2 text-xs text-zinc-500">{row.niche}</p>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {STAGES.map(st => {
          const n = stageCount(st.states)
          const tone = st.key === 'failed' && n
            ? 'bg-rose-900/60 text-rose-200'
            : n ? 'bg-zinc-800 text-zinc-200' : 'bg-zinc-900 text-zinc-600'
          return <span key={st.key} className={`rounded px-2 py-0.5 text-[11px] ${tone}`}>{st.label} {n}</span>
        })}
      </div>

      <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded bg-zinc-950/60 py-1"><div className="text-sm text-zinc-100">{row.total}</div><div className="text-zinc-500">Items</div></div>
        <div className="rounded bg-zinc-950/60 py-1"><div className="text-sm text-zinc-100">{row.avg_virality}</div><div className="text-zinc-500">Ø Viral</div></div>
        <div className="rounded bg-zinc-950/60 py-1"><div className="text-sm text-zinc-100">{row.published_24h}</div><div className="text-zinc-500">24h Live</div></div>
      </div>

      {row.youtube && (
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-zinc-500">
          <span className="uppercase tracking-wide text-zinc-600">YouTube</span>
          <span className="text-emerald-400">{row.youtube.online} live</span>
          <span>·</span>
          <span className="text-sky-400">{row.youtube.scheduled} sched</span>
          {row.youtube.deleted > 0 && (<><span>·</span><span className="text-rose-400">{row.youtube.deleted} gelöscht</span></>)}
        </div>
      )}

      <div className="mt-3 space-y-1 text-xs text-zinc-400">
        <div>Nächster Slot: <span className="text-zinc-200">{fmt(row.next_publish_at)}</span></div>
        <div className="truncate">Letztes: {row.last_published
          ? (row.last_published.url
            ? <a href={row.last_published.url} target="_blank" rel="noreferrer" className="text-indigo-400 hover:underline">{row.last_published.topic}</a>
            : <span className="text-zinc-300">{row.last_published.topic}</span>)
          : <span className="text-zinc-600">—</span>}</div>
      </div>

      <div className="mt-3 flex gap-2">
        <button onClick={() => onOpen(row.id)} className="flex-1 rounded bg-indigo-700 px-3 py-1.5 text-sm hover:bg-indigo-600">Öffnen</button>
        <button disabled={busy} onClick={gen} className="rounded bg-zinc-800 px-3 py-1.5 text-sm hover:bg-zinc-700 disabled:opacity-50">⚡ Ideen</button>
        <button onClick={() => setEdit(e => !e)} className={`rounded px-3 py-1.5 text-sm ${edit ? 'bg-zinc-600' : 'bg-zinc-800 hover:bg-zinc-700'}`}>⚙</button>
      </div>

      {edit && raw && <ChannelEdit raw={raw} onSaved={() => { setEdit(false); onChange() }} onCancel={() => setEdit(false)} />}
    </div>
  )
}

export default function Overview({ rows, channels, onOpen, onChange }) {
  if (!rows?.length) return <div className="p-6 text-zinc-500">Keine Kanäle. Lege einen unter Settings an.</div>
  const rawById = Object.fromEntries((channels || []).map(c => [c.id, c]))
  return (
    <div className="grid grid-cols-1 gap-4 p-6 sm:grid-cols-2 xl:grid-cols-3">
      {rows.map(row => (
        <Tile key={row.id} row={row} raw={rawById[row.id]} onOpen={onOpen} onChange={onChange} />
      ))}
    </div>
  )
}
