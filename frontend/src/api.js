const j = (r) => { if (!r.ok) throw new Error(r.statusText); return r.json() }

export const api = {
  items: () => fetch('/api/items').then(j),
  channels: () => fetch('/api/channels').then(j),
  settings: () => fetch('/api/settings').then(j),
  saveSettings: (s) => fetch('/api/settings', { method: 'PUT',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(s) }).then(j),
  createChannel: (c) => fetch('/api/channels', { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(c) }).then(j),
  createItem: (i) => fetch('/api/items', { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(i) }).then(j),
  patchItem: (id, p) => fetch(`/api/items/${id}`, { method: 'PATCH',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }).then(j),
  approve: (id) => fetch(`/api/items/${id}/approve`, { method: 'POST' }).then(j),
  reject: (id, reason) => fetch(`/api/items/${id}/reject`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }) }).then(j),
  retry: (id) => fetch(`/api/items/${id}/retry`, { method: 'POST' }).then(j),
  deleteItem: (id) => fetch(`/api/items/${id}`, { method: 'DELETE' }).then(j),
  generateIdeas: (chId, count = 5) =>
    fetch(`/api/channels/${chId}/generate_ideas?count=${count}`, { method: 'POST' }).then(j),
  ingest: (chId, source) =>
    fetch(`/api/channels/${chId}/ingest`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ source }) }).then(j),
  overview: () => fetch('/api/overview').then(j),
  patchChannel: (id, p) => fetch(`/api/channels/${id}`, { method: 'PATCH',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }).then(j),
  analyticsOverview: () => fetch('/api/analytics/overview').then(j),
  analyticsVideo: (id) => fetch(`/api/analytics/video/${id}`).then(j),
  reconcile: () => fetch('/api/youtube/reconcile', { method: 'POST' }).then(j),
  refreshStats: () => fetch('/api/youtube/stats', { method: 'POST' }).then(j),
  refreshAnalytics: () => fetch('/api/youtube/analytics', { method: 'POST' }).then(j),
}
