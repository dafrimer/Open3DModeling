export interface Example {
  id: string;
  name: string;
  prompt: string;
}

export interface Parameter {
  key: string;
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  unit: string;
}

export interface Part {
  name: string;
  reference: boolean;
}

export interface FitScene {
  title: string;
  instructions: string;
  part: string;
  approach: [number, number, number]; // Starting offset in glTF axes, in mm.
  limit: number; // Maximum progress; 1 is the authored, seated pose.
  result: string;
}

export interface Design {
  revision: string;
  kind: string;
  name: string;
  summary: string;
  parameters: Parameter[];
  parts: Part[];
  scene?: FitScene;
  dimensions: [number, number, number];
  files: Record<'glb' | 'step' | 'stl' | '3mf', string>;
}

export function artifactUrl(path: string): string {
  const url = new URL(path, window.location.origin);
  if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol)) {
    throw new Error('The server returned a file URL outside this workspace.');
  }
  return url.href;
}

async function request<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method,
    signal,
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => undefined) as { detail?: unknown } | undefined;
    const detail = payload?.detail;
    if (typeof detail === 'string') throw new Error(detail);
    if (Array.isArray(detail)) {
      const message = detail.map((error) => {
        if (typeof error?.msg !== 'string') return '';
        const field = Array.isArray(error.loc)
          ? error.loc.filter((part: unknown) => part !== 'body').join('.')
          : '';
        return field ? `${field}: ${error.msg}` : error.msg;
      }).filter(Boolean).join('; ');
      if (message) throw new Error(message);
    }
    throw new Error(`Request failed (${response.status}${response.statusText ? ` ${response.statusText}` : ''}).`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  examples: () => request<Example[]>('/api/examples'),
  promptEngine: () => request<{ provider: 'recipes' } | { provider: 'openrouter'; model: string }>('/api/prompt-engine'),
  design: (prompt: string, revision?: string) => request<Design>('/api/design', 'POST', { prompt, revision }),
  get: (revision: string) => request<Design>(`/api/design/${encodeURIComponent(revision)}`),
  resize: (revision: string, parameters: Record<string, number>, signal: AbortSignal) =>
    request<Design>(`/api/design/${encodeURIComponent(revision)}`, 'PATCH', { parameters }, signal),
};
