// Bespoke, dependency-free SVG-Charts (kein Recharts: leaner Bundle, kein React-19-
// Peer-Risk, voller Look-Control). Alles skaliert ueber viewBox.

const num = (p) => (typeof p === 'number' ? p : p.v)

// Mini-Flaechen-Sparkline fuer Kanal-Kacheln.
export function Sparkline({ points, accent = '#818cf8', height = 40 }) {
  const vals = (points || []).map(num)
  if (vals.length < 2) return <div style={{ height }} />
  const w = 120, h = height, pad = 3
  const min = Math.min(...vals), max = Math.max(...vals)
  const span = max - min || 1
  const x = (i) => pad + (i * (w - 2 * pad)) / (vals.length - 1)
  const y = (v) => h - pad - ((v - min) * (h - 2 * pad)) / span
  const line = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const area = `${line} L${x(vals.length - 1).toFixed(1)},${h} L${x(0).toFixed(1)},${h} Z`
  const gid = 'spark' + accent.replace('#', '')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="w-full" style={{ height }}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={accent} stopOpacity="0.30" />
          <stop offset="100%" stopColor={accent} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${gid})`} />
      <path d={line} fill="none" stroke={accent} strokeWidth="1.6"
        strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

// Horizontaler 0..max-Meter (Retention/CTR) mit Glow.
export function Meter({ value, max = 100, accent = '#818cf8', format }) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, (value / max) * 100))
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10">
        <div className="h-full rounded-full transition-all duration-700 ease-spring"
          style={{ width: `${pct}%`, background: accent, boxShadow: `0 0 8px ${accent}55` }} />
      </div>
      <span className="nums w-12 shrink-0 text-right text-[11px] text-zinc-400">
        {value == null ? '—' : format ? format(value) : value}
      </span>
    </div>
  )
}

// Mehrlinien-Trend (28d Views je Kanal). series: [{slug, accent, points:[{t,v}]}]
export function TrendChart({ series, height = 240 }) {
  const active = (series || []).filter((s) => s.points && s.points.length > 1)
  if (!active.length) {
    return (
      <div className="grid place-items-center text-sm text-zinc-600" style={{ height }}>
        Noch keine Verlaufsdaten — Snapshots sammeln sich ab dem ersten Stats-Poll.
      </div>
    )
  }
  const w = 760, h = height, padL = 6, padR = 6, padT = 14, padB = 8
  const allV = active.flatMap((s) => s.points.map((p) => p.v))
  const maxV = Math.max(...allV, 1)
  const n = Math.max(...active.map((s) => s.points.length))
  const x = (i) => padL + (i * (w - padL - padR)) / (n - 1)
  const y = (v) => padT + (h - padT - padB) * (1 - v / maxV)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="w-full" style={{ height }}>
      {active.map((s) => {
        const pts = s.points
        const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')
        const area = `${line} L${x(pts.length - 1).toFixed(1)},${h - padB} L${x(0).toFixed(1)},${h - padB} Z`
        const gid = 'trend' + s.accent.replace('#', '')
        return (
          <g key={s.slug}>
            <defs>
              <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={s.accent} stopOpacity="0.18" />
                <stop offset="100%" stopColor={s.accent} stopOpacity="0" />
              </linearGradient>
            </defs>
            <path d={area} fill={`url(#${gid})`} />
            <path d={line} fill="none" stroke={s.accent} strokeWidth="2"
              strokeLinejoin="round" strokeLinecap="round" />
            <circle cx={x(pts.length - 1)} cy={y(pts[pts.length - 1].v)} r="2.6" fill={s.accent} />
          </g>
        )
      })}
    </svg>
  )
}
