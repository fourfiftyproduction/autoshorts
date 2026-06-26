import { useEffect, useState } from 'react'
import { api } from './api'
import { Sparkline, Meter, TrendChart } from './charts'

// Per-Kanal-Accent (Ethereal-Glass: ein Akzent pro Kanal, sonst Indigo).
const ACCENTS = { ocean: '#22d3ee', animal: '#fbbf24', brain: '#a78bfa', universe: '#818cf8' }
const accentFor = (slug) => ACCENTS[slug] || '#818cf8'

const fmtN = (n) => {
  n = n || 0
  if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + 'M'
  if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + 'K'
  return String(n)
}
const pct1 = (v) => (v == null ? '—' : v.toFixed(1) + '%')
const pct2 = (v) => (v == null ? '—' : v.toFixed(2) + '%')
const ago = (iso) => {
  if (!iso) return null
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 90) return 'gerade eben'
  if (s < 5400) return Math.round(s / 60) + ' Min'
  if (s < 129600) return Math.round(s / 3600) + ' Std'
  return Math.round(s / 86400) + ' Tagen'
}

const Spinner = () => (
  <span className="inline-block h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
)

// Double-Bezel: aeussere Schale (Hairline + Padding) + innerer Kern (eigener bg + Inset-Highlight).
function Shell({ glow, className = '', children }) {
  return (
    <div className={`rounded-[1.6rem] bg-white/[0.03] p-1.5 ring-1 ring-white/10 ${className}`}>
      <div className="relative h-full overflow-hidden rounded-[1.25rem] bg-zinc-950/60 ring-1 ring-white/5
                      shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        {glow && (
          <div className="pointer-events-none absolute -right-10 -top-14 h-40 w-40 rounded-full opacity-25 blur-3xl"
            style={{ background: glow }} />
        )}
        {children}
      </div>
    </div>
  )
}

function Kpi({ label, value, sub, accent, big }) {
  return (
    <Shell glow={accent} className={big ? 'sm:col-span-2' : ''}>
      <div className="flex h-full flex-col justify-between gap-3 p-5">
        <span className="text-[10px] uppercase tracking-[0.22em] text-zinc-500">{label}</span>
        <div>
          <div className={`nums font-bold leading-none tracking-tight text-zinc-50 ${big ? 'text-5xl' : 'text-3xl'}`}>{value}</div>
          {sub && <div className="mt-1.5 text-xs text-zinc-500">{sub}</div>}
        </div>
      </div>
    </Shell>
  )
}

function Action({ onClick, busy, label }) {
  return (
    <button onClick={onClick} disabled={busy}
      className="group flex items-center gap-2 rounded-full bg-white/5 px-4 py-2 text-xs font-medium text-zinc-200
                 ring-1 ring-white/10 ease-spring transition-all duration-300
                 hover:bg-white/10 hover:ring-white/20 active:scale-[0.97] disabled:opacity-50">
      <span>{label}</span>
      <span className="grid h-5 w-5 place-items-center rounded-full bg-white/10 ease-spring transition-transform duration-300 group-hover:translate-x-0.5">
        {busy ? <Spinner /> : '↻'}
      </span>
    </button>
  )
}

const BADGES = {
  published: ['Live', 'bg-emerald-500/15 text-emerald-300 ring-emerald-400/25'],
  scheduled: ['Scheduled', 'bg-sky-500/15 text-sky-300 ring-sky-400/25'],
  failed: ['Failed', 'bg-rose-500/15 text-rose-300 ring-rose-400/25'],
  rejected: ['Rejected', 'bg-rose-500/15 text-rose-300 ring-rose-400/25'],
  expired: ['Expired', 'bg-zinc-500/15 text-zinc-400 ring-zinc-400/20'],
}
function Badge({ state, yt }) {
  const [text, cls] = yt === 'deleted'
    ? ['Deleted', 'bg-rose-500/10 text-rose-300 ring-rose-400/30']
    : BADGES[state] || ['Draft', 'bg-zinc-500/15 text-zinc-400 ring-zinc-400/20']
  return <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ring-1 ${cls}`}>{text}</span>
}

function ChannelCard({ ch }) {
  const accent = accentFor(ch.slug)
  return (
    <Shell glow={accent}>
      <div className="group flex h-full flex-col gap-4 p-5 ease-spring transition-transform duration-500 hover:-translate-y-0.5">
        <div className="flex items-center gap-2.5">
          <span className="h-2.5 w-2.5 rounded-full" style={{ background: accent, boxShadow: `0 0 10px ${accent}` }} />
          <h3 className="font-semibold tracking-tight text-zinc-100">{ch.name}</h3>
          <span className="ml-auto rounded-full bg-white/5 px-2 py-0.5 text-[10px] uppercase tracking-wide text-zinc-400 ring-1 ring-white/10">
            {ch.slug || '—'}
          </span>
        </div>

        <div className="flex items-end gap-5">
          <div>
            <div className="nums text-3xl font-bold tracking-tight text-zinc-50">{fmtN(ch.views)}</div>
            <div className="text-[11px] uppercase tracking-wider text-zinc-500">Views</div>
          </div>
          <div className="pb-0.5">
            <div className="nums text-lg font-semibold text-zinc-200">{ch.subs > 0 ? '+' : ''}{fmtN(ch.subs)}</div>
            <div className="text-[11px] uppercase tracking-wider text-zinc-500">Subs 28d</div>
          </div>
          <div className="ml-auto w-28 self-stretch">
            <Sparkline points={ch.spark} accent={accent} height={46} />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-x-5 gap-y-2 text-[11px]">
          <div>
            <div className="mb-1 flex justify-between text-zinc-500"><span>Retention</span></div>
            <Meter value={ch.avg_retention} max={100} accent={accent} format={pct1} />
          </div>
          <div>
            <div className="mb-1 flex justify-between text-zinc-500"><span>CTR</span></div>
            <Meter value={ch.avg_ctr} max={12} accent={accent} format={pct2} />
          </div>
        </div>

        <div className="mt-auto flex gap-1.5 pt-1 text-[11px]">
          <Pill tone="emerald">{ch.online} live</Pill>
          <Pill tone="sky">{ch.scheduled} scheduled</Pill>
          {ch.draft > 0 && <Pill tone="zinc">{ch.draft} draft</Pill>}
          {ch.failed > 0 && <Pill tone="rose">{ch.failed} failed</Pill>}
          {ch.deleted > 0 && <Pill tone="rose">{ch.deleted} deleted</Pill>}
        </div>
      </div>
    </Shell>
  )
}

const TONES = {
  emerald: 'bg-emerald-500/12 text-emerald-300 ring-emerald-400/20',
  sky: 'bg-sky-500/12 text-sky-300 ring-sky-400/20',
  zinc: 'bg-white/5 text-zinc-400 ring-white/10',
  rose: 'bg-rose-500/12 text-rose-300 ring-rose-400/20',
}
const Pill = ({ tone, children }) => (
  <span className={`nums rounded-full px-2 py-0.5 ring-1 ${TONES[tone]}`}>{children}</span>
)

function SortTh({ k, sort, setSort, children, className = '' }) {
  return (
    <th className={`cursor-pointer select-none px-3 py-2 font-medium text-zinc-500 hover:text-zinc-300 ${className}`}
      onClick={() => setSort(k)}>
      <span className={sort === k ? 'text-zinc-200' : ''}>{children}</span>
    </th>
  )
}

function VideoTable({ videos }) {
  const [sort, setSort] = useState('views')
  const rows = [...(videos || [])].sort((a, b) => {
    const av = a[sort] ?? -1, bv = b[sort] ?? -1
    return bv - av
  })
  if (!rows.length) return <div className="p-6 text-sm text-zinc-600">Noch keine Videos mit Daten.</div>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-white/10 text-[11px] uppercase tracking-wider">
          <tr>
            <th className="px-3 py-2 font-medium text-zinc-500">Video</th>
            <SortTh k="views" sort={sort} setSort={setSort} className="text-right">Views</SortTh>
            <th className="px-3 py-2 font-medium text-zinc-500">Status</th>
            <SortTh k="retention" sort={sort} setSort={setSort} className="w-40">Retention</SortTh>
            <SortTh k="ctr" sort={sort} setSort={setSort} className="w-40">CTR</SortTh>
            <th className="px-3 py-2" />
          </tr>
        </thead>
        <tbody>
          {rows.map((v) => {
            const accent = accentFor(v.channel_slug)
            return (
              <tr key={v.id} className="border-b border-white/5 ease-spring transition-colors duration-200 hover:bg-white/[0.03]">
                <td className="max-w-[22rem] px-3 py-2.5">
                  <div className="flex items-center gap-2.5">
                    <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: accent }} />
                    <span className="truncate text-zinc-200">{v.topic || '—'}</span>
                  </div>
                </td>
                <td className="nums px-3 py-2.5 text-right font-medium text-zinc-100">{fmtN(v.views)}</td>
                <td className="px-3 py-2.5"><Badge state={v.state} yt={v.youtube_state} /></td>
                <td className="px-3 py-2.5"><Meter value={v.retention} max={100} accent={accent} format={pct1} /></td>
                <td className="px-3 py-2.5"><Meter value={v.ctr} max={12} accent={accent} format={pct2} /></td>
                <td className="px-3 py-2.5 text-right">
                  {v.url
                    ? <a href={v.url} target="_blank" rel="noreferrer"
                        className="text-zinc-500 ease-spring transition-colors duration-200 hover:text-zinc-200">↗</a>
                    : <span className="text-zinc-700">·</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Section({ eyebrow, title, right, children }) {
  return (
    <section className="as-rise">
      <div className="mb-4 flex items-end gap-3">
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-zinc-600">{eyebrow}</div>
          <h2 className="text-lg font-semibold tracking-tight text-zinc-100">{title}</h2>
        </div>
        {right && <div className="ml-auto">{right}</div>}
      </div>
      {children}
    </section>
  )
}

export default function Analytics() {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')

  const load = () => api.analyticsOverview().then(setData).catch((e) => setErr(String(e.message || e)))
  useEffect(() => {
    load()
    const t = setInterval(load, 20000)
    return () => clearInterval(t)
  }, [])

  const run = (key, fn) => async () => {
    setBusy(key); setErr('')
    try { await fn(); await load() }
    catch (e) { setErr(String(e.message || e)) }
    finally { setBusy('') }
  }

  const t = data?.totals || {}
  const channels = data?.channels || []
  const lag = data?.as_of ? `Analytics-Stand: vor ${ago(data.as_of)}` : 'Analytics noch nicht geholt'
  const series = channels.map((c) => ({ slug: c.slug, accent: accentFor(c.slug), points: c.spark }))

  return (
    <div className="relative min-h-[calc(100vh-3.5rem)]">
      {/* Ethereal-Glass: fixe, weiche Mesh-Orbs hinter dem Content (pointer-events-none). */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -left-32 top-10 h-96 w-96 rounded-full bg-indigo-600/10 blur-[120px]" />
        <div className="absolute right-0 top-1/3 h-80 w-80 rounded-full bg-cyan-500/10 blur-[120px]" />
        <div className="absolute bottom-0 left-1/3 h-72 w-72 rounded-full bg-violet-600/10 blur-[120px]" />
      </div>

      <div className="relative mx-auto max-w-7xl px-6 py-8">
        {/* Header */}
        <div className="as-rise mb-8 flex flex-wrap items-center gap-4">
          <div>
            <div className="text-[10px] uppercase tracking-[0.25em] text-zinc-600">AutoShorts · Analytics</div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight text-zinc-50">Performance-Übersicht</h1>
          </div>
          <span className="flex items-center gap-2 rounded-full bg-white/5 px-3 py-1 text-[11px] text-zinc-400 ring-1 ring-white/10">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400 as-pulse" />{lag} · ~48h Lag
          </span>
          <div className="ml-auto flex flex-wrap gap-2">
            <Action label="Reconcile" busy={busy === 'rec'} onClick={run('rec', api.reconcile)} />
            <Action label="Stats" busy={busy === 'stat'} onClick={run('stat', api.refreshStats)} />
            <Action label="Analytics" busy={busy === 'an'} onClick={run('an', api.refreshAnalytics)} />
          </div>
        </div>

        {err && <div className="as-rise mb-6 rounded-xl bg-rose-950/40 px-4 py-2 text-sm text-rose-300 ring-1 ring-rose-500/20">{err}</div>}

        {/* KPI-Bento */}
        <div className="as-rise mb-10 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <Kpi big label="Total Views" value={fmtN(t.views)} sub={`${t.channels || 0} Kanäle`} accent="#818cf8" />
          <Kpi label="Subs gewonnen" value={`${t.subs > 0 ? '+' : ''}${fmtN(t.subs)}`} sub="letzte 28 Tage" accent="#22d3ee" />
          <Kpi label="Live" value={t.live ?? 0} sub="öffentlich auf YouTube" accent="#34d399" />
          <Kpi label="Scheduled" value={t.scheduled ?? 0} sub="wartet auf publishAt" accent="#38bdf8" />
          <Kpi label="Ø Retention" value={pct1(t.avg_retention)} sub="averageViewPercentage" accent="#a78bfa" />
          <Kpi label="Ø CTR" value={pct2(t.avg_ctr)} sub="impression click-through" accent="#fbbf24" />
        </div>

        {/* Kanäle */}
        <Section eyebrow="Pro Kanal" title="Kanäle">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
            {channels.length
              ? channels.map((c) => <ChannelCard key={c.id} ch={c} />)
              : <div className="text-sm text-zinc-600">Keine Kanäle.</div>}
          </div>
        </Section>

        {/* Trends */}
        <div className="mt-10">
          <Section eyebrow="28 Tage" title="View-Verlauf"
            right={
              <div className="flex flex-wrap gap-3 text-[11px]">
                {channels.map((c) => (
                  <span key={c.id} className="flex items-center gap-1.5 text-zinc-400">
                    <span className="h-2 w-2 rounded-full" style={{ background: accentFor(c.slug) }} />{c.slug}
                  </span>
                ))}
              </div>
            }>
            <Shell>
              <div className="p-5"><TrendChart series={series} height={240} /></div>
            </Shell>
          </Section>
        </div>

        {/* Top-Videos */}
        <div className="mt-10">
          <Section eyebrow="Bestenliste" title="Top-Videos">
            <Shell>
              <div className="p-1"><VideoTable videos={data?.videos} /></div>
            </Shell>
          </Section>
        </div>
      </div>
    </div>
  )
}
