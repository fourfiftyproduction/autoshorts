import { useEffect, useState } from 'react'
import { api } from './api'

const GATE_LABELS = {
  script_review: 'Skript-Review (Gate 1)',
  video_review: 'Video-Review (Gate 2)',
  publish_approval: 'Publish-Freigabe (Gate 3)',
}

export default function Settings() {
  const [s, setS] = useState(null)
  useEffect(() => { api.settings().then(setS) }, [])
  if (!s) return null

  const save = (next) => { setS(next); api.saveSettings(next) }

  const brand = s.brand || {}
  const setBrand = (k, v) => save({ ...s, brand: { ...brand, [k]: v } })

  return (
    <div className="mx-auto max-w-xl p-6 flex flex-col gap-6">
      <section>
        <h2 className="mb-2 font-semibold">Marken-Profil</h2>
        <p className="mb-3 text-xs text-zinc-400">
          Wird in Ideen-, Skript- und Meta-Prompts injiziert — hält alle Videos on-brand (Niche, Zielgruppe, Stimme).
        </p>
        <div className="flex flex-col gap-2">
          {[
            ['name', 'Marken-Name', 'The Abstract'],
            ['handle', 'Handle', '@theabstract'],
            ['tagline', 'Tagline', 'Research, explained.'],
          ].map(([k, label, ph]) => (
            <input key={k} placeholder={`${label} — ${ph}`} value={brand[k] || ''}
              onChange={e => setBrand(k, e.target.value)}
              className="w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
          ))}
          {[
            ['niche', 'Niche (worüber)'],
            ['audience', 'Zielgruppe'],
            ['persona', 'Persona / Stimme / Ton'],
          ].map(([k, label]) => (
            <textarea key={k} placeholder={label} value={brand[k] || ''} rows={2}
              onChange={e => setBrand(k, e.target.value)}
              className="w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
          ))}
          <div className="mt-1 flex items-center gap-3">
            <input placeholder="Caption-Font — Arial Black" value={brand.caption_font || ''}
              onChange={e => setBrand('caption_font', e.target.value)}
              className="flex-1 rounded bg-zinc-900 px-3 py-2 text-sm" />
            <label className="flex items-center gap-2 text-xs text-zinc-400">
              Highlight
              <input type="color" value={brand.caption_highlight || '#FFFF00'}
                onChange={e => setBrand('caption_highlight', e.target.value)}
                className="h-8 w-12 rounded bg-zinc-900" />
            </label>
          </div>
          <p className="text-xs text-zinc-500">Font + aktive-Wort-Farbe der Captions. Font muss auf dem System installiert sein.</p>
        </div>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Review-Gates</h2>
        <p className="mb-3 text-xs text-zinc-400">
          Aus = Stufe läuft automatisch durch (Vollautomatik wenn alle aus).
        </p>
        {Object.entries(GATE_LABELS).map(([k, label]) => (
          <label key={k} className="mb-2 flex items-center gap-3 text-sm">
            <input type="checkbox" checked={s.gates[k]}
              onChange={e => save({ ...s, gates: { ...s.gates, [k]: e.target.checked } })} />
            {label}
          </label>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Plattformen</h2>
        {Object.keys(s.platforms).map(p => (
          <label key={p} className="mb-2 flex items-center gap-3 text-sm capitalize">
            <input type="checkbox" checked={s.platforms[p]}
              onChange={e => save({ ...s, platforms: { ...s.platforms, [p]: e.target.checked } })} />
            {p}
          </label>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">YouTube-Sichtbarkeit</h2>
        <select value={s.publish_privacy || 'private'}
          onChange={e => save({ ...s, publish_privacy: e.target.value })}
          className="w-full rounded bg-zinc-900 px-3 py-2 text-sm">
          <option value="private">private (nur du)</option>
          <option value="unlisted">unlisted (per Link)</option>
          <option value="public">public (öffentlich)</option>
        </select>
        <p className="mt-1 text-xs text-zinc-500">Gilt nur für YouTube. TikTok/Instagram posten gemäß ihrem Standard — während Tests dort Plattform abschalten.</p>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Asset-Quellen (Priorität, CSV)</h2>
        <input value={s.asset_priority.join(',')}
          onChange={e => save({ ...s, asset_priority: e.target.value.split(',').map(x => x.trim()) })}
          className="w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
        <p className="mt-1 text-xs text-zinc-500">verfügbar: cloudflare (KI-Bild), pexels (Stock)</p>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Cloudflare Workers AI (FLUX, gratis)</h2>
        <input placeholder="Account ID" value={s.cloudflare_account_id || ''}
          onChange={e => save({ ...s, cloudflare_account_id: e.target.value })}
          className="mb-2 w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
        <input type="password" placeholder="API Token" value={s.cloudflare_api_token || ''}
          onChange={e => save({ ...s, cloudflare_api_token: e.target.value })}
          className="w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
        <p className="mt-1 text-xs text-zinc-500">dash.cloudflare.com → Account-ID aus URL, Token mit Workers-AI-Recht.</p>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Skript-Frische (Text-Gehirn aktuell halten)</h2>
        <select value={s.script_freshness || 'rss'}
          onChange={e => save({ ...s, script_freshness: e.target.value })}
          className="w-full rounded bg-zinc-900 px-3 py-2 text-sm">
          <option value="off">off (nur LLM-Wissen)</option>
          <option value="rss">rss (Google-News-Schlagzeilen, gratis)</option>
          <option value="articles">articles (Headlines + Artikel-Text, gratis, ~10-20s)</option>
          <option value="search">search (Google-Grounding, Paid-Key, ~80s/Call)</option>
        </select>
        <p className="mt-1 text-xs text-zinc-500">rss = gratis & instant. articles = gratis, liest die Artikel hinter den Schlagzeilen (tiefer, ~10-20s). search = echte Live-Fakten, braucht Paid-Key unten (Grounding 5k/Monat gratis, dann Mini-Kosten).</p>
        <input type="password" placeholder="Gemini Paid-Key (nur für search)" value={s.gemini_paid_api_key || ''}
          onChange={e => save({ ...s, gemini_paid_api_key: e.target.value })}
          className="mt-2 w-full rounded bg-zinc-900 px-3 py-2 text-sm" />
        <p className="mt-1 text-xs text-zinc-500">Key mit aktiviertem Billing (entsperrt Grounding). Bulk-Generierung läuft weiter über den Free-Key — dieser wird nur für search-Calls benutzt.</p>
      </section>
    </div>
  )
}
