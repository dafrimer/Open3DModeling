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

interface PlanOperation {
  mode: 'add' | 'cut';
  shape: 'box' | 'cylinder_x' | 'cylinder_y' | 'cylinder_z';
  origin: [number, number, number]; // Lower corner of the operation bounds in CAD XYZ mm.
  size: [number, number, number];
}

export interface Design {
  revision: string;
  kind: string;
  name: string;
  summary: string;
  parameters: Parameter[];
  parts: Part[];
  scene?: FitScene;
  plan?: { operations: PlanOperation[] };
  dimensions: [number, number, number];
  files: Record<'glb' | 'step' | 'stl' | '3mf', string>;
}

export interface SandboxProp {
  shape: 'ball' | 'peg' | 'box';
  position: [number, number]; // Fractions across the printable footprint, in viewer X and Z.
  size: [number, number, number]; // Millimeters: width, depth, height.
}

export interface SandboxScene {
  title: string;
  instructions: string;
  props: SandboxProp[];
}

export interface ModelChoice {
  id: string;
  provider: string;
}

type ModelCatalog =
  | { backend: 'recipes'; models: []; defaults: Record<string, never> }
  | { backend: 'openrouter'; models: ModelChoice[]; defaults: { design: string; sandbox: string } };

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
  models: () => request<ModelCatalog>('/api/models'),
  design: (prompt: string, revision?: string, model?: string) =>
    request<Design>('/api/design', 'POST', { prompt, revision, model }),
  get: (revision: string) => request<Design>(`/api/design/${encodeURIComponent(revision)}`),
  sandbox: (revision: string, goal: string, signal: AbortSignal, model?: string) =>
    request<SandboxScene>(`/api/design/${encodeURIComponent(revision)}/sandbox`, 'POST', { goal, model }, signal),
  resize: (revision: string, parameters: Record<string, number>, signal: AbortSignal) =>
    request<Design>(`/api/design/${encodeURIComponent(revision)}`, 'PATCH', { parameters }, signal),
};
