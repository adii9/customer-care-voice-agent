import { PipecatClient } from '@pipecat-ai/client-js';
import { SmallWebRTCTransport } from '@pipecat-ai/small-webrtc-transport';
import { CaseView, el, fill, label, sentimentBar } from './shared';
import { backdrop, OrbMode, VoiceOrb, webglAvailable } from './orb';

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const transcript = $<HTMLDivElement>('transcript');
const statusEl = $<HTMLSpanElement>('status');
const callBtn = $<HTMLButtonElement>('call');
const hangBtn = $<HTMLButtonElement>('hangup');
const caseEl = $<HTMLDivElement>('case');
const textForm = $<HTMLFormElement>('textform');
const textInput = $<HTMLInputElement>('textinput');
const botAudio = $<HTMLAudioElement>('botaudio');

const caption = $<HTMLParagraphElement>('caption');

const gl = webglAvailable();
const orb = gl ? new VoiceOrb($<HTMLDivElement>('orb')) : null;
if (gl) backdrop($<HTMLDivElement>('backdrop'));
else document.body.classList.add('no-webgl');

const CAPTIONS: Record<OrbMode, string> = {
  idle: 'Lena is ready when you are', connecting: 'Connecting you to Lena', listening: 'Listening…',
  speaking: 'Lena is speaking', thinking: 'Lena is thinking', ended: 'Call ended',
};
let mode: OrbMode = 'idle';
function setMode(m: OrbMode) {
  mode = m;
  orb?.setMode(m);
  caption.textContent = CAPTIONS[m];
  caption.dataset.mode = m;
}
if (orb) orb.onActivity = (who) => {
  if (mode !== 'listening') return;
  caption.textContent = who === 'bot' ? CAPTIONS.speaking : who === 'user' ? 'You are speaking' : CAPTIONS.listening;
  caption.dataset.mode = who === 'bot' ? 'speaking' : 'listening';
};

let client: PipecatClient | null = null;
let textSession: string | null = null;
let busy = false;

function setStatus(kind: 'idle' | 'connecting' | 'live' | 'ended' | 'error', text: string) {
  statusEl.className = `status ${kind}`;
  statusEl.textContent = text;
}

function addLine(role: 'user' | 'assistant' | 'system', text: string) {
  transcript.querySelector('.empty')?.remove();
  const who = role === 'user' ? 'You' : role === 'assistant' ? 'Lena' : '';
  transcript.append(el('div', { class: `line ${role}` }, who ? el('span', { class: 'who' }, who) : null, el('p', {}, text)));
  transcript.scrollTop = transcript.scrollHeight;
  if (role === 'assistant') orb?.bump(0.5);
}

function renderCase(c: CaseView) {
  const a = c.assessment;
  fill(caseEl,
    el('dl', {},
      el('dt', {}, 'Customer'), el('dd', {}, c.customer ? `${c.customer.name} (${c.customer.id})` : 'not identified yet'),
      el('dt', {}, 'Issue'), el('dd', {}, label(a.category)),
      el('dt', {}, 'Mood'), el('dd', {}, sentimentBar(a.sentiment), ` ${a.frustration} frustration`),
      el('dt', {}, 'Understanding'), el('dd', {}, `${Math.round(a.confidence * 100)}%`),
      a.customer_goal ? el('dt', {}, 'Goal') : null, a.customer_goal ? el('dd', {}, a.customer_goal) : null,
      el('dt', {}, 'Status'), el('dd', {}, el('span', { class: `pill ${c.status}` }, c.status)),
    ),
    c.actions.length ? el('h3', {}, 'What Lena did') : null,
    c.actions.length ? el('ul', { class: 'actions' }, ...c.actions.map((x) =>
      el('li', { class: x.ok ? '' : 'failed' }, el('code', {}, x.tool), ' ', x.summary))) : null,
    c.commitments.length ? el('h3', {}, 'Next steps promised') : null,
    c.commitments.length ? el('ul', {}, ...c.commitments.map((x) => el('li', {}, x))) : null,
    c.escalation ? el('div', { class: `banner ${c.escalation.priority}` },
      el('b', {}, `Handed to a specialist (${c.escalation.priority})`), el('br'), c.escalation.reason,
      c.handover_id ? el('div', { class: 'muted' }, `Handover ${c.handover_id} · ${c.escalation.requested_by}`) : null) : null,
  );
}

async function startCall() {
  if (client) return;
  setStatus('connecting', 'Connecting…');
  setMode('connecting');
  callBtn.hidden = true;
  transcript.replaceChildren();
  const pc = new PipecatClient({
    transport: new SmallWebRTCTransport(),
    enableMic: true,
    enableCam: false,
    callbacks: {
      onServerMessage: (data: { type?: string; role?: 'user' | 'assistant'; text?: string; case?: CaseView }) => {
        if (data.type === 'transcript' && data.role && data.text) addLine(data.role, data.text);
        if (data.type === 'case' && data.case) renderCase(data.case);
      },
      onTrackStarted: (track, participant) => {
        if (track.kind !== 'audio') return;
        if (participant?.local) { orb?.attach(new MediaStream([track]), 'user'); return; }
        const stream = new MediaStream([track]);
        botAudio.srcObject = stream;
        botAudio.play().catch(() => {});
        orb?.attach(stream, 'bot');
      },
      onDisconnected: () => endCall('Call ended'),
    },
  });
  client = pc;
  try {
    await pc.initDevices();
    await pc.connect({ webrtcRequestParams: { endpoint: '/api/calls/offer' } });
    setStatus('live', 'Live');
    setMode('listening');
    hangBtn.hidden = false;
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    addLine('system', /permission|NotAllowed/i.test(msg) ? 'Microphone access was blocked. Allow it and try again, or type below.'
      : /429|busy/i.test(msg) ? 'All lines are busy. Please try again in a minute.' : `Could not connect: ${msg}`);
    endCall('Not connected', 'error');
  }
}

function endCall(text: string, kind: 'ended' | 'error' = 'ended') {
  const pc = client;
  client = null;
  pc?.disconnect().catch(() => {});
  setStatus(kind, text);
  orb?.detachAll();
  setMode('ended');
  hangBtn.hidden = true;
  callBtn.hidden = false;
  callBtn.textContent = 'Call again';
}

async function hangUp() {
  try { client?.sendClientMessage('hangup'); } catch { /* already gone */ }
  await new Promise((r) => setTimeout(r, 200));
  endCall('Call ended');
}

async function sendText(e: Event) {
  e.preventDefault();
  const text = textInput.value.trim();
  if (!text || busy) return;
  if (client) { addLine('system', 'You are on a voice call. Hang up to switch to text.'); return; }
  busy = true;
  textInput.value = '';
  try {
    if (!textSession) {
      transcript.replaceChildren();
      const r = await fetch('/api/text/sessions', { method: 'POST' });
      if (!r.ok) throw new Error(await r.text());
      const start = await r.json();
      setMode('idle');
      textSession = start.session_id;
      addLine('assistant', start.reply);
      renderCase(start.case);
    }
    addLine('user', text);
    setStatus('live', 'Lena is typing…');
    setMode('thinking');
    const r = await fetch(`/api/text/sessions/${textSession}/turns`, {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }),
    });
    if (!r.ok) {
      if (r.status === 404 || r.status === 409) textSession = null;
      throw new Error(r.status === 429 ? 'Too many messages, please wait a moment.' : `Error ${r.status}`);
    }
    const out = await r.json();
    addLine('assistant', out.reply);
    renderCase(out.case);
    if (out.ended) {
      textSession = null;
      addLine('system', out.handover_id ? `Conversation handed to a specialist (${out.handover_id}).` : 'Conversation ended.');
      setStatus('ended', 'Ended');
      setMode('ended');
    } else {
      setStatus('idle', 'Ready');
      setMode('idle');
    }
  } catch (err) {
    addLine('system', err instanceof Error ? err.message : String(err));
    setStatus('error', 'Error');
    setMode('idle');
  } finally {
    busy = false;
  }
}

callBtn.addEventListener('click', startCall);
hangBtn.addEventListener('click', hangUp);
textForm.addEventListener('submit', sendText);
