import { el, fill, label, sentimentBar, time } from './shared';
import { backdrop, webglAvailable } from './orb';

if (webglAvailable()) backdrop(document.getElementById('backdrop') as HTMLDivElement);

interface Handover {
  id: string; session_id: string; created_at: string; status: string; claimed_by: string | null; priority: string;
  reason: string; triggers: string[]; requested_by: string; channel: string;
  customer: Record<string, unknown> | null; verified: boolean; category: string; sentiment: number;
  frustration: string; confidence: number; issue_summary: string; customer_wants: string;
  suggested_next_action: string; open_questions: string[];
  actions_taken: { tool: string; summary: string; ok: boolean; ts: string }[]; commitments: string[];
  transcript: { role: string; text: string; ts: string }[]; summary_source: string;
}

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const queueEl = $<HTMLUListElement>('queue');
const detailEl = $<HTMLElement>('detail');
const liveEl = $<HTMLSpanElement>('live');
const tokenForm = $<HTMLFormElement>('tokenform');
const tokenInput = $<HTMLInputElement>('token');

const handovers = new Map<string, Handover>();
let selected: string | null = null;
let token = sessionStorage.getItem('console-token') ?? '';
const RANK: Record<string, number> = { urgent: 0, high: 1, normal: 2 };

const headers = () => (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(path, { ...init, headers: { ...headers(), 'content-type': 'application/json' } });
  if (r.status === 401) { tokenForm.hidden = false; throw new Error('unauthorised'); }
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

function renderQueue() {
  const items = [...handovers.values()].sort((a, b) =>
    (a.status === 'waiting' ? 0 : 1) - (b.status === 'waiting' ? 0 : 1) || RANK[a.priority] - RANK[b.priority] ||
    b.created_at.localeCompare(a.created_at));
  if (!items.length) { queueEl.replaceChildren(el('li', { class: 'muted' }, 'No handovers yet.')); return; }
  queueEl.replaceChildren(...items.map((h) => {
    const li = el('li', { class: `qitem ${h.id === selected ? 'sel' : ''} ${h.status}` },
      el('div', { class: 'qhead' }, el('span', { class: `pill ${h.priority}` }, h.priority),
        el('b', {}, (h.customer?.name as string) ?? 'Unidentified caller'), el('span', { class: 'muted' }, time(h.created_at))),
      el('div', { class: 'qreason' }, h.reason),
      el('div', { class: 'muted' }, `${label(h.category)} · ${h.status}${h.claimed_by ? ` by ${h.claimed_by}` : ''}`));
    li.addEventListener('click', () => { selected = h.id; renderQueue(); renderDetail(); });
    return li;
  }));
}

function renderDetail() {
  const h = selected ? handovers.get(selected) : null;
  if (!h) return;
  const c = h.customer ?? {};
  const claim = el('button', { class: 'primary' }, h.status === 'waiting' ? 'Take this call' : `Claimed by ${h.claimed_by}`);
  claim.toggleAttribute('disabled', h.status !== 'waiting');
  claim.addEventListener('click', async () => {
    const name = prompt('Your name') ?? '';
    if (!name.trim()) return;
    const updated = await api<Handover>(`/api/console/handovers/${h.id}/claim`, { method: 'POST', body: JSON.stringify({ agent: name.trim() }) });
    handovers.set(updated.id, updated); renderQueue(); renderDetail();
  });
  fill(detailEl,
    el('div', { class: 'dhead' },
      el('div', {}, el('h2', {}, `${h.id} `, el('span', { class: `pill ${h.priority}` }, h.priority)),
        el('p', { class: 'muted' }, `${h.channel} · ${time(h.created_at)} · requested by ${h.requested_by} · summary by ${h.summary_source}`)),
      claim),
    el('div', { class: `banner ${h.priority}` }, el('b', {}, 'Why: '), h.reason,
      h.triggers.length ? el('div', { class: 'muted' }, `Triggers: ${h.triggers.join(', ')}`) : null),
    el('div', { class: 'grid2' },
      el('section', {}, el('h3', {}, 'Summary'), el('p', {}, h.issue_summary),
        el('h3', {}, 'Customer wants'), el('p', {}, h.customer_wants),
        el('h3', {}, 'Suggested next action'), el('p', { class: 'next' }, h.suggested_next_action),
        h.open_questions.length ? el('h3', {}, 'Open questions') : null,
        h.open_questions.length ? el('ul', {}, ...h.open_questions.map((q) => el('li', {}, q))) : null),
      el('section', {}, el('h3', {}, 'Customer'),
        el('dl', {}, ...Object.entries(c).flatMap(([k, v]) => [el('dt', {}, label(k)), el('dd', {}, Array.isArray(v) ? v.join(', ') : String(v ?? '—'))]),
          el('dt', {}, 'verified'), el('dd', {}, h.verified ? 'yes' : 'no'),
          el('dt', {}, 'issue'), el('dd', {}, label(h.category)),
          el('dt', {}, 'mood'), el('dd', {}, sentimentBar(h.sentiment), ` ${h.frustration}`)),
      ),
    ),
    el('h3', {}, 'What the AI did'),
    h.actions_taken.length ? el('ul', { class: 'actions' }, ...h.actions_taken.map((a) =>
      el('li', { class: a.ok ? '' : 'failed' }, el('code', {}, a.tool), ' ', a.summary))) : el('p', { class: 'muted' }, 'Nothing yet.'),
    h.commitments.length ? el('h3', {}, 'Promised to the customer') : null,
    h.commitments.length ? el('ul', {}, ...h.commitments.map((x) => el('li', {}, x))) : null,
    el('details', {}, el('summary', {}, `Full transcript (${h.transcript.length} turns)`),
      el('div', { class: 'transcript small' }, ...h.transcript.map((t) =>
        el('div', { class: `line ${t.role === 'caller' ? 'user' : 'assistant'}` },
          el('span', { class: 'who' }, t.role === 'caller' ? 'Caller' : 'Lena'), el('p', {}, t.text))))),
  );
}

async function load() {
  try {
    const list = await api<Handover[]>('/api/console/handovers');
    list.forEach((h) => handovers.set(h.id, h));
    if (!selected && list.length) selected = list.find((h) => h.status === 'waiting')?.id ?? list[0].id;
    renderQueue();
    renderDetail();
    connectStream();
  } catch { liveEl.className = 'status error'; liveEl.textContent = 'Sign in'; }
}

function connectStream() {
  const es = new EventSource(`/api/console/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`);
  es.onopen = () => { liveEl.className = 'status live'; liveEl.textContent = 'Live'; };
  es.onerror = () => { liveEl.className = 'status error'; liveEl.textContent = 'Reconnecting…'; };
  es.onmessage = (e) => {
    const event = JSON.parse(e.data);
    if (event.type === 'handover') {
      const fresh = !handovers.has(event.handover.id);
      handovers.set(event.handover.id, event.handover);
      if (fresh && !selected) selected = event.handover.id;
      renderQueue();
      if (selected === event.handover.id) renderDetail();
      if (fresh) document.title = `(${[...handovers.values()].filter((h) => h.status === 'waiting').length}) Agent console`;
    }
  };
}

tokenForm.addEventListener('submit', (e) => {
  e.preventDefault();
  token = tokenInput.value.trim();
  sessionStorage.setItem('console-token', token);
  tokenForm.hidden = true;
  load();
});

load();
