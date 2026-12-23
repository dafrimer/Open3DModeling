import { api, artifactUrl } from './api';
import type { Design, Parameter } from './api';
import { assistantIcon, downloadIcon, exampleIcon, layout, partIcon, referenceIcon } from './layout';
import { CadViewer } from './viewer';
import './styles.css';

function element<T extends HTMLElement = HTMLElement>(id: string): T {
  const node = document.getElementById(id);
  if (!node) throw new Error(`Missing workspace element: ${id}`);
  return node as T;
}

function message(node: HTMLElement, text: string): void {
  node.textContent = text;
  node.hidden = !text;
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

const measurement = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });

element('app').innerHTML = layout;
const form = element<HTMLFormElement>('design-form');
const prompt = element<HTMLTextAreaElement>('prompt');
const submit = element<HTMLButtonElement>('submit-prompt');
const chat = element('conversation-log');
const viewport = element('viewport');
const canvasError = element('canvas-error');
const canvasLoading = element('canvas-loading');
const canvasEmpty = element('canvas-empty');
const modelStatus = element('model-status');
const parameters = element('parameters');
const resizeStatus = element('parameter-status');
const resizeError = element('parameter-error');
const retryResize = element<HTMLButtonElement>('retry-parameters');
const previewControls = element<HTMLFieldSetElement>('preview-controls');
const fitControls = element<HTMLFieldSetElement>('fit-controls');
const physicsToggle = element<HTMLButtonElement>('physics-toggle');
const physicsReset = element<HTMLButtonElement>('physics-reset');
const physicsStatus = element('physics-status');
const physicsError = element('physics-error');
const bedSize = element<HTMLSelectElement>('bed-size');
const workspace = element('workspace');
const compactLayout = window.matchMedia('(max-width: 780px)');
const section = element<HTMLInputElement>('section-slider');
const explode = element<HTMLInputElement>('explode-toggle');
const references = element<HTMLInputElement>('references-toggle');
const cameraButtons = ['reset-view', 'zoom-out', 'zoom-in'].map(element<HTMLButtonElement>);

let viewer: CadViewer | undefined;
let viewerUnavailable = '';
try {
  viewer = new CadViewer(viewport);
} catch (error) {
  viewerUnavailable = `The interactive preview is unavailable: ${errorText(error)}`;
}

let design: Design | undefined;
let promptBusy = false;
let previewVersion = 0;
let previewState: 'empty' | 'loading' | 'ready' | 'error' = 'empty';
type Mode = 'editor' | 'try' | 'build';
let mode: Mode = 'editor';
let physicsState: 'off' | 'loading' | 'running' = 'off';
const drafts = new Map<string, number>();
let resizeVersion = 0;
let resizeTimer: number | undefined;
let resizeWork: { controller: AbortController; result: Promise<boolean> } | undefined;

interface ParameterRow {
  root: HTMLElement;
  label: HTMLLabelElement;
  input: HTMLInputElement;
  output: HTMLOutputElement;
}
const rows = new Map<string, ParameterRow>();

function setAvailability(): void {
  for (const { input } of rows.values()) input.disabled = promptBusy;
  retryResize.disabled = promptBusy;
  const cameraEnabled = !!viewer && previewState !== 'empty' && previewState !== 'error';
  for (const button of cameraButtons) button.disabled = !cameraEnabled;
  previewControls.hidden = !design;
  previewControls.disabled = previewState !== 'ready';
  element('try-empty').hidden = !!design;
  fitControls.disabled = physicsState !== 'off';
  explode.disabled = (design?.parts.length ?? 0) < 2 || references.checked;
  references.disabled = !design?.parts.some((part) => part.reference);
}

function setPromptBusy(busy: boolean, busyLabel = 'Working…'): void {
  promptBusy = busy;
  form.setAttribute('aria-busy', String(busy));
  submit.disabled = busy;
  prompt.readOnly = busy;
  element('submit-label').textContent = busy ? busyLabel : (design ? 'Revise' : 'Generate');
  setAvailability();
}

function setPreviewState(state: typeof previewState, label: string, error = ''): void {
  previewState = state;
  viewport.dataset.modelState = state;
  viewport.setAttribute('aria-busy', String(state === 'loading'));
  modelStatus.textContent = label;
  modelStatus.dataset.state = state;
  canvasEmpty.hidden = state !== 'empty';
  canvasLoading.hidden = state !== 'loading';
  element('canvas-loading-label').textContent = label;
  message(canvasError, error);
  setAvailability();
}

function setPreviewOptions(): void {
  const fitPreview = mode === 'try' && physicsState === 'off';
  const height = section.valueAsNumber;
  const description = height === 100 ? 'Full model' : `${height}% height`;
  element<HTMLOutputElement>('section-value').value = description;
  section.setAttribute('aria-valuetext', description);
  viewer?.setOptions({
    section: fitPreview ? height : 100,
    exploded: fitPreview && explode.checked && !explode.disabled,
    hideReferences: mode === 'try' && (!fitPreview || (references.checked && !references.disabled)),
    bedSize: mode === 'build' ? Number(bedSize.value) : 0,
  });
}

function revealWorkspace(): void {
  if (compactLayout.matches) workspace.scrollIntoView({ block: 'start' });
}

function selectMode(tab: HTMLButtonElement): void {
  const next = tab.dataset.mode as Mode;
  if (mode === 'try' && next !== 'try') stopPhysics();
  mode = next;
  for (const item of tabs) {
    const selected = tab === item;
    item.setAttribute('aria-selected', String(selected));
    item.tabIndex = selected ? 0 : -1;
    element(`${item.dataset.mode}-panel`).hidden = !selected;
  }
  setPreviewOptions();
  revealWorkspace();
}

const tabs = Array.from(document.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
for (const tab of tabs) {
  tab.addEventListener('click', () => selectMode(tab));
  tab.addEventListener('keydown', (event) => {
    const index = tabs.indexOf(tab);
    let next: number;
    switch (event.key) {
      case 'ArrowRight': next = (index + 1) % tabs.length; break;
      case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break;
      case 'Home': next = 0; break;
      case 'End': next = tabs.length - 1; break;
      default: return;
    }
    event.preventDefault();
    selectMode(tabs[next]);
    tabs[next].focus({ preventScroll: true });
  });
}
section.addEventListener('input', setPreviewOptions);
explode.addEventListener('change', setPreviewOptions);
references.addEventListener('change', () => {
  setAvailability();
  setPreviewOptions();
});
for (const button of document.querySelectorAll<HTMLButtonElement>('[data-generate-design]')) {
  button.addEventListener('click', () => prompt.focus());
}

function updatePhysicsControls(state: typeof physicsState): void {
  physicsState = state;
  physicsToggle.textContent = state === 'off' ? 'Drop test' : state === 'loading' ? 'Cancel drop' : 'Stop drop test';
  physicsToggle.setAttribute('aria-pressed', String(state !== 'off'));
  physicsReset.hidden = state !== 'running';
  message(physicsStatus, state === 'off' ? '' : state === 'loading' ? 'Preparing rigid-body preview…' : 'Drag the part, then release it.');
  element('physics-note').hidden = state !== 'running';
  setAvailability();
  setPreviewOptions();
}

function stopPhysics(): void {
  if (physicsState === 'off') return;
  viewer?.stopPhysics();
  updatePhysicsControls('off');
  viewer?.reset();
}

function physicsFailed(detail: string): void {
  stopPhysics();
  message(physicsError, `Drop test unavailable: ${detail}`);
}

function runPhysics(): void {
  if (!viewer || previewState !== 'ready') return;
  message(physicsError, '');
  updatePhysicsControls('loading');
  try {
    viewer.startPhysics(
      () => updatePhysicsControls('running'),
      (moving) => message(physicsStatus, moving ? 'Drag the part, then release it.' : 'Part at rest. Drag it to drop it again.'),
      physicsFailed,
    );
  } catch (error) {
    physicsFailed(errorText(error));
  }
}

physicsToggle.addEventListener('click', () => {
  if (physicsState === 'off') runPhysics();
  else stopPhysics();
});
physicsReset.addEventListener('click', runPhysics);
cameraButtons[0].addEventListener('click', () => viewer?.reset());
cameraButtons[1].addEventListener('click', () => viewer?.zoom(1.23));
cameraButtons[2].addEventListener('click', () => viewer?.zoom(1 / 1.23));

function showParameterValue(row: ParameterRow, value: number, unit: string): void {
  const text = `${measurement.format(value)}${unit ? ` ${unit}` : ''}`;
  row.output.value = text;
  row.input.setAttribute('aria-valuetext', text);
}

function createParameterRow(key: string): ParameterRow {
  const root = document.createElement('div');
  root.className = 'parameter-row';
  const heading = document.createElement('div');
  heading.className = 'parameter-heading';
  const label = document.createElement('label');
  const input = document.createElement('input');
  const output = document.createElement('output');
  input.type = 'range';
  input.name = key;
  input.dataset.parameter = key;
  heading.append(label, output);
  root.append(heading, input);
  const row = { root, label, input, output };
  input.addEventListener('input', () => {
    const parameter = design?.parameters.find((item) => item.key === key);
    if (!parameter || promptBusy) return;
    const value = input.valueAsNumber;
    showParameterValue(row, value, parameter.unit);
    stageResize(parameter, value);
  });
  return row;
}

function renderParameters(values: Parameter[]): void {
  const unchanged = rows.size === values.length && values.every((parameter, index) =>
    rows.get(parameter.key)?.root === parameters.children[index]);
  if (!unchanged) {
    const next = new Map(values.map(({ key }) => [key, rows.get(key) ?? createParameterRow(key)]));
    rows.clear();
    for (const [key, row] of next) rows.set(key, row);
    parameters.replaceChildren(...Array.from(rows.values(), (row) => row.root));
  }
  values.forEach((parameter, index) => {
    const row = rows.get(parameter.key)!;
    const id = `parameter-${index}`;
    row.label.htmlFor = id;
    row.label.textContent = parameter.label;
    row.input.id = id;
    row.input.min = String(parameter.min);
    row.input.max = String(parameter.max);
    row.input.step = String(parameter.step);
    row.input.value = String(parameter.value);
    row.output.htmlFor.value = id;
    showParameterValue(row, parameter.value, parameter.unit);
  });
  message(element('parameters-empty'), values.length ? '' : 'This design has no adjustable dimensions.');
}

function renderParts(record: Design): void {
  element('part-count').textContent = String(record.parts.length);
  message(element('parts-empty'), record.parts.length ? '' : 'This design has no listed parts.');
  element('parts').replaceChildren(...record.parts.map(({ name, reference }) => {
    const li = document.createElement('li');
    li.className = `part-row ${reference ? 'reference-part' : 'design-part'}`;
    const badge = document.createElement('span');
    badge.className = 'part-symbol';
    badge.innerHTML = reference ? referenceIcon : partIcon;
    const info = document.createElement('span');
    const title = document.createElement('strong');
    title.textContent = name;
    const type = document.createElement('small');
    type.textContent = reference ? 'Fit reference' : 'Design part';
    info.append(title, type);
    li.append(badge, info);
    return li;
  }));
}

const exportFormats = [
  ['step', 'STEP', 'CAD solid'],
  ['stl', 'STL', 'Triangle mesh'],
  ['3mf', '3MF', 'Print mesh'],
] as const;

function renderBedFit(): void {
  if (!design) return;
  const size = Number(bedSize.value);
  const fits = design.dimensions[0] <= size && design.dimensions[1] <= size;
  const fit = element('bed-fit');
  fit.dataset.fits = String(fits);
  fit.textContent = fits ? 'Fits this bed in the shown orientation.' : 'Footprint exceeds this bed in the shown orientation.';
}

bedSize.addEventListener('change', () => {
  renderBedFit();
  setPreviewOptions();
});

function renderExports(record: Design): void {
  element('exports-empty').hidden = true;
  element('exports').hidden = false;
  renderBedFit();
  element('model-dimensions').replaceChildren(...record.dimensions.map((value, index) => {
    const item = document.createElement('div');
    const axis = document.createElement('dt');
    axis.textContent = 'XYZ'[index];
    const length = document.createElement('dd');
    length.textContent = `${measurement.format(value)} mm`;
    item.append(axis, length);
    return item;
  }));
  const links: HTMLAnchorElement[] = [];
  const errors: string[] = [];
  for (const [key, label, description] of exportFormats) {
    try {
      const link = document.createElement('a');
      link.href = artifactUrl(record.files[key]);
      link.download = '';
      link.className = 'export-link';
      link.setAttribute('aria-label', `Download ${label}`);
      link.innerHTML = `<span><strong>${label}</strong><small>${description}</small></span>${downloadIcon}`;
      links.push(link);
    } catch (error) {
      errors.push(`${label}: ${errorText(error)}`);
    }
  }
  element('export-links').replaceChildren(...links);
  message(element('export-error'), errors.join(' '));
}

async function showPreview(record: Design, reset: boolean): Promise<void> {
  stopPhysics();
  const version = ++previewVersion;
  if (!viewer) {
    setPreviewState('error', 'Preview unavailable', viewerUnavailable);
    return;
  }
  setPreviewState('loading', 'Loading model…');
  setPreviewOptions();
  try {
    await viewer.show(record, reset);
    if (version === previewVersion) setPreviewState('ready', 'Model ready');
  } catch (error) {
    if (version === previewVersion) setPreviewState('error', 'Preview unavailable', errorText(error));
  }
}

function showDesign(record: Design, reset: boolean): void {
  design = record;
  const url = new URL(window.location.href);
  url.searchParams.set('revision', record.revision);
  window.history.replaceState(window.history.state, '', url);
  element('design-title').textContent = record.name;
  viewport.dataset.revision = record.revision;
  prompt.placeholder = 'Describe what you want to change…';
  element('prompt-hint').textContent = 'Continues this design';
  renderParameters(record.parameters);
  renderParts(record);
  renderExports(record);
  void showPreview(record, reset);
}

function stageResize(parameter: Parameter, value: number): void {
  window.clearTimeout(resizeTimer);
  ++resizeVersion;
  resizeWork?.controller.abort();
  resizeWork = undefined;
  if (value === parameter.value) drafts.delete(parameter.key);
  else drafts.set(parameter.key, value);
  message(resizeError, '');
  retryResize.hidden = true;
  message(resizeStatus, drafts.size ? 'Changes pending…' : '');
  if (drafts.size) resizeTimer = window.setTimeout(() => { void saveParameters(); }, 320);
}

function saveParameters(): Promise<boolean> {
  window.clearTimeout(resizeTimer);
  if (!design || !drafts.size) return Promise.resolve(true);
  if (resizeWork) return resizeWork.result;
  const version = resizeVersion;
  const revision = design.revision;
  const controller = new AbortController();
  message(resizeStatus, 'Updating dimensions…');
  message(resizeError, '');
  retryResize.hidden = true;
  const result = (async () => {
    try {
      const record = await api.resize(revision, Object.fromEntries(drafts), controller.signal);
      if (version !== resizeVersion) return false;
      drafts.clear();
      showDesign(record, false);
      message(resizeStatus, 'Dimensions updated.');
      return true;
    } catch (error) {
      if (version === resizeVersion) {
        message(resizeStatus, '');
        message(resizeError, errorText(error));
        retryResize.hidden = false;
      }
      return false;
    } finally {
      if (version === resizeVersion) resizeWork = undefined;
    }
  })();
  resizeWork = { controller, result };
  return result;
}
retryResize.addEventListener('click', () => { void saveParameters(); });

function appendMessage(role: 'user' | 'assistant', text: string, title?: string): HTMLElement {
  const item = document.createElement('article');
  item.className = `chat-message chat-${role}`;
  const heading = document.createElement('strong');
  if (role === 'assistant') heading.innerHTML = assistantIcon;
  heading.append(role === 'user' ? 'You' : title ?? 'Design assistant');
  const content = document.createElement('p');
  content.textContent = text;
  item.append(heading, content);
  chat.hidden = false;
  chat.append(item);
  chat.scrollTop = chat.scrollHeight;
  return item;
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const text = prompt.value.trim();
  if (!text || promptBusy) return;
  const errorNode = element('design-error');
  message(errorNode, '');
  setPromptBusy(true, design ? 'Revising…' : 'Generating…');
  const userMessage = appendMessage('user', text);
  try {
    if (!(await saveParameters())) {
      throw new Error('The dimension changes could not be saved. Correct or retry them in Editor before revising.');
    }
    const previous = design;
    if (!previous) setPreviewState('loading', 'Generating design…');
    const record = await api.design(text, previous?.revision);
    showDesign(record, !previous || previous.kind !== record.kind);
    appendMessage('assistant', record.summary, record.name);
    prompt.value = '';
    revealWorkspace();
  } catch (error) {
    userMessage.remove();
    chat.hidden = !chat.childElementCount;
    message(errorNode, errorText(error));
    if (!design) setPreviewState('empty', 'No model');
  } finally {
    setPromptBusy(false);
  }
});
prompt.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});

async function loadExamples(): Promise<void> {
  const status = element('examples-status');
  try {
    const examples = await api.examples();
    element('examples').replaceChildren(...examples.map((example) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'example-button';
      button.dataset.example = example.id;
      const title = document.createElement('span');
      title.textContent = example.name;
      button.append(title);
      button.insertAdjacentHTML('beforeend', exampleIcon);
      button.addEventListener('click', () => {
        if (promptBusy) return;
        prompt.value = example.prompt;
        message(element('design-error'), '');
        prompt.focus();
      });
      return button;
    }));
    message(status, examples.length ? '' : 'No starter prompts are available.');
  } catch (error) {
    message(status, `Could not load starter prompts: ${errorText(error)}`);
  }
}

async function restoreRevision(revision: string): Promise<void> {
  setPromptBusy(true, 'Loading…');
  setPreviewState('loading', 'Loading revision…');
  try {
    const record = await api.get(revision);
    showDesign(record, true);
    appendMessage('assistant', record.summary, record.name);
    revealWorkspace();
  } catch (error) {
    message(element('design-error'), errorText(error));
    setPreviewState('empty', 'No model');
  } finally {
    setPromptBusy(false);
  }
}

setPreviewOptions();
void loadExamples();
const revision = new URLSearchParams(window.location.search).get('revision');
if (revision) void restoreRevision(revision);
