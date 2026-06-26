import { useState, useEffect } from 'react'
import { api } from './api'

const Btn = ({ onClick, color, children }) => (
  <button onClick={onClick}
    className={`rounded px-2 py-1 text-xs ${color} hover:brightness-110`}>{children}</button>
)

export default function Card({ item, onChange }) {
  const [open, setOpen] = useState(false)
  const [script, setScript] = useState(item.script)
  const [meta, setMeta] = useState(item.publish_meta_json)

  useEffect(() => { setScript(item.script); setMeta(item.publish_meta_json) }, [item.id])

  const approve = () => api.approve(item.id).then(onChange)
  const reject = () => {
    const reason = prompt('Grund?') || 'rejected'
    api.reject(item.id, reason).then(onChange)
  }
  const retry = () => api.retry(item.id).then(onChange)
  const del = (e) => {
    e.stopPropagation()
    if (confirm(`"${item.topic}" loeschen?`)) api.deleteItem(item.id).then(onChange)
  }
  const saveScript = () => api.patchItem(item.id, { script }).then(onChange)
  const saveMeta = () => api.patchItem(item.id, { publish_meta_json: meta }).then(onChange)

  let published = {}
  try { published = JSON.parse(item.published_json || '{}') } catch { /* malformed -> empty */ }

  const score = item.virality_score || 0
  const scoreColor = score >= 75 ? 'bg-emerald-800 text-emerald-200'
    : score >= 50 ? 'bg-amber-800 text-amber-200'
    : 'bg-zinc-700 text-zinc-300'

  return (
    <div className="rounded-md bg-zinc-800/80 p-2 text-sm shadow">
      <div className="flex items-start gap-1">
        {score > 0 && (
          <span title={item.virality_reason || ''}
            className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${scoreColor}`}>{score}</span>
        )}
        <div className="flex-1 cursor-pointer font-medium" onClick={() => setOpen(!open)}>
          {item.topic}
        </div>
        <button onClick={del} title="Loeschen"
          className="shrink-0 rounded px-1 text-xs text-zinc-500 hover:bg-red-900/50 hover:text-red-300">✕</button>
      </div>
      {item.error_message && (
        <div className="mt-1 rounded bg-red-950/60 p-1 text-xs text-red-300">{item.error_message}</div>
      )}
      {open && (
        <div className="mt-2 flex flex-col gap-2">
          {item.state === 'script_review' && (
            <>
              <textarea value={script} onChange={e => setScript(e.target.value)} rows={6}
                className="w-full rounded bg-zinc-900 p-2 text-xs" />
              <div className="flex gap-1">
                <Btn onClick={saveScript} color="bg-zinc-600">Speichern</Btn>
                <Btn onClick={approve} color="bg-emerald-700">✓ Rendern</Btn>
                <Btn onClick={reject} color="bg-red-800">✗</Btn>
              </div>
            </>
          )}
          {(item.state === 'video_review' || item.state === 'publish_approval') && item.video_path && (
            <video src={`/media/${item.id}`} controls className="max-h-72 rounded" />
          )}
          {item.state === 'video_review' && (
            <div className="flex gap-1">
              <Btn onClick={approve} color="bg-emerald-700">✓ Weiter</Btn>
              <Btn onClick={reject} color="bg-red-800">✗ Ablehnen</Btn>
            </div>
          )}
          {item.state === 'publish_approval' && (
            <>
              <textarea value={meta} onChange={e => setMeta(e.target.value)} rows={8}
                className="w-full rounded bg-zinc-900 p-2 font-mono text-xs" />
              <div className="flex gap-1">
                <Btn onClick={saveMeta} color="bg-zinc-600">Speichern</Btn>
                <Btn onClick={approve} color="bg-emerald-700">🚀 Publish</Btn>
              </div>
            </>
          )}
          {item.state === 'published' && (
            <div className="flex flex-col gap-1 text-xs">
              {Object.entries(published).map(([p, r]) => (
                <div key={p} className={String(r).startsWith('http') ? 'text-emerald-400' : 'text-red-400'}>
                  {p}: {String(r).startsWith('http') ? <a href={r} target="_blank" rel="noreferrer" className="underline">{r}</a> : String(r)}
                </div>
              ))}
            </div>
          )}
          {item.state === 'failed' && <Btn onClick={retry} color="bg-amber-700">↻ Retry</Btn>}
        </div>
      )}
    </div>
  )
}
