export interface Assessment {
  category: string; sentiment: number; frustration: string; confidence: number; customer_goal: string;
}
export interface CaseView {
  id: string; channel: string; status: string; customer: { id: string; name: string } | null; verified: boolean;
  assessment: Assessment; actions: { tool: string; summary: string; ok: boolean; ts: string }[];
  commitments: string[]; triggers: string[];
  escalation: { reason: string; priority: string; triggers: string[]; requested_by: string } | null;
  handover_id: string | null;
}

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Record<string, string> = {},
  ...children: (Node | string | null | undefined)[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const c of children) if (c !== null && c !== undefined) node.append(c);
  return node;
}

export const label = (s: string) => s.replace(/_/g, ' ');

export function sentimentBar(value: number): HTMLElement {
  const pct = Math.round(((value + 1) / 2) * 100);
  const tone = value <= -0.5 ? 'bad' : value < 0.2 ? 'mid' : 'good';
  const bar = el('div', { class: 'meter', title: `sentiment ${value.toFixed(1)}` },
    el('div', { class: `fill ${tone}`, style: `width:${pct}%` }));
  return bar;
}

export function time(iso: string): string {
  try { return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); } catch { return iso; }
}

/** replaceChildren that skips null/undefined (conditional sections). */
export function fill(parent: HTMLElement, ...children: (Node | string | null | undefined)[]): void {
  parent.replaceChildren(...children.filter((c): c is Node | string => c !== null && c !== undefined));
}
