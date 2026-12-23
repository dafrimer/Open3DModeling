import { api, artifactUrl } from './api';
import type { Design, FitScene, ModelChoice, Parameter } from './api';
import { assistantIcon, downloadIcon, exampleIcon, layout, partIcon, referenceIcon } from './layout';
import { CadViewer } from './viewer';
import { pegTargets } from './sandbox-geometry';
import type { PegTarget } from './sandbox-geometry';
import { formatFitNote, formatLength, lengthInput, millimeters } from './units';
import type { LengthUnit } from './units';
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

const unitsKey = 'open3dmodeling:measurement-units';

function preferredUnit(): LengthUnit {
  try { return localStorage.getItem(unitsKey) === 'in' ? 'in' : 'mm'; }
  catch { return 'mm'; }
}

element('app').innerHTML = layout;
const form = element<HTMLFormElement>('design-form');
const prompt = element<HTMLTextAreaElement>('prompt');
const designModel = element<HTMLSelectElement>('design-model');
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
const fitCard = element('fit-scene');
const fitTitle = element('fit-title');
const fitInstructions = element('fit-instructions');
const fitPlay = element<HTMLButtonElement>('fit-play');
const fitReset = element<HTMLButtonElement>('fit-reset');
const fitSlider = element<HTMLInputElement>('fit-progress');
const fitValue = element<HTMLOutputElement>('fit-progress-value');
const fitResult = element('fit-result');
const inspectToggle = element<HTMLButtonElement>('inspect-toggle');
const fitControls = element<HTMLFieldSetElement>('fit-controls');
const physicsToggle = element<HTMLButtonElement>('physics-toggle');
const physicsReset = element<HTMLButtonElement>('physics-reset');
const physicsStatus = element('physics-status');
const physicsError = element('physics-error');
const sandboxToggle = element<HTMLButtonElement>('sandbox-toggle');
const sandboxBall = element<HTMLButtonElement>('sandbox-ball');
const sandboxStatus = element('sandbox-status');
const sandboxError = element('sandbox-error');
const pegTarget = element<HTMLSelectElement>('peg-target');
const pegDiameter = element<HTMLInputElement>('peg-diameter');
const pegResult = element('peg-result');
const sandboxGoal = element<HTMLInputElement>('sandbox-goal');
const sandboxModel = element<HTMLSelectElement>('sandbox-model');
const sandboxGenerate = element<HTMLButtonElement>('sandbox-generate');
const bedSize = element<HTMLSelectElement>('bed-size');
const unitsSwitch = element<HTMLSelectElement>('measurement-units');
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
let lengthUnit = preferredUnit();
let promptBusy = false;
let previewVersion = 0;
let previewState: 'empty' | 'loading' | 'ready' | 'error' = 'empty';
type Mode = 'editor' | 'try' | 'build';
let mode: Mode = 'editor';
let physicsState: 'off' | 'loading' | 'running' = 'off';
let physicsTool: 'drop' | 'sandbox' = 'drop';
let sandboxBalls = 0;
let measuredPeg: number | undefined;
let pegDiameterMm: number | undefined;
let pegHeightMm: number | undefined;
let targets: PegTarget[] = [];
let modelsConfigured = false;
let sandboxRequest: AbortController | undefined;
let fitScene: FitScene | undefined;
let inspectGeometry = false;
let fitProgress = 0;
let fitFrame: number | undefined;
const fitDuration = 1800;
const drafts = new Map<string, number>();
let resizeVersion = 0;
let resizeTimer: number | undefined;
let resizeWork: { controller: AbortController; result: Promise<boolean> } | undefined;

interface ParameterRow {
  root: HTMLElement;
  label: HTMLLabelElement;
  input: HTMLInputElement;
  number: HTMLInputElement;
  unit: HTMLElement;
}
const rows = new Map<string, ParameterRow>();

function setAvailability(): void {
  for (const { input, number } of rows.values()) input.disabled = number.disabled = promptBusy;
  retryResize.disabled = promptBusy;
  const cameraEnabled = !!viewer && previewState !== 'empty' && previewState !== 'error';
  for (const button of cameraButtons) button.disabled = !cameraEnabled;
  previewControls.hidden = !design;
  previewControls.disabled = previewState !== 'ready';
  element('try-empty').hidden = !!design;
  fitCard.hidden = !fitScene || inspectGeometry || physicsState !== 'off';
  element('fit-unavailable').hidden = !!fitScene || previewState !== 'ready' || physicsState !== 'off';
  inspectToggle.hidden = !fitScene || physicsState !== 'off';
  inspectToggle.textContent = inspectGeometry ? 'Back to fit scene' : 'Inspect geometry';
  fitControls.hidden = (!!fitScene && !inspectGeometry) || physicsState !== 'off';
  fitControls.disabled = physicsState !== 'off';
  const sandboxActive = physicsState !== 'off' && physicsTool === 'sandbox';
  sandboxToggle.hidden = physicsState !== 'off' && !sandboxActive;
  physicsToggle.hidden = sandboxActive;
  element('sandbox-controls').hidden = !sandboxActive;
  element('sandbox-pegs').hidden = physicsState !== 'running' || !targets.length;
  const canPlan = sandboxActive && physicsState === 'running' && modelsConfigured;
  element('sandbox-ai').hidden = !canPlan;
  element('sandbox-model-status').hidden = !sandboxActive || physicsState !== 'running' || modelsConfigured;
  element('design-model-field').hidden = !modelsConfigured;
  designModel.disabled = !modelsConfigured || promptBusy;
  sandboxModel.disabled = sandboxGenerate.disabled = !canPlan || !!sandboxRequest;
  sandboxBall.disabled = physicsState !== 'running' || sandboxBalls === 6;
  element<HTMLButtonElement>('sandbox-reset').disabled = physicsState !== 'running';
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
  const tryPreview = mode === 'try' && physicsState === 'off';
  const geometryPreview = tryPreview && (!fitScene || inspectGeometry);
  const height = section.valueAsNumber;
  const description = height === 100 ? 'Full model' : `${height}% height`;
  element<HTMLOutputElement>('section-value').value = description;
  section.setAttribute('aria-valuetext', description);
  viewer?.setOptions({
    section: geometryPreview ? height : 100,
    exploded: geometryPreview && explode.checked && !explode.disabled,
    hideReferences: mode === 'try' && (!tryPreview || (geometryPreview && references.checked && !references.disabled)),
    bedSize: mode === 'build' ? Number(bedSize.value) : 0,
    fit: tryPreview && !!fitScene && !inspectGeometry,
  });
}

function revealWorkspace(): void {
  if (compactLayout.matches) workspace.scrollIntoView({ block: 'start' });
}

function selectMode(tab: HTMLButtonElement): void {
  const next = tab.dataset.mode as Mode;
  const leavingTry = mode === 'try' && next !== 'try';
  mode = next;
  workspace.dataset.mode = mode;
  if (leavingTry) {
    stopPhysics();
    resetFit();
    inspectGeometry = false;
    setAvailability();
  }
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

function renderFit(): void {
  const finished = !!fitScene && fitProgress === fitScene.limit;
  const percent = fitProgress === 1 ? 100 : Math.min(99, Math.round(fitProgress * 100));
  const value = `${percent}%`;
  fitSlider.valueAsNumber = fitProgress;
  if (fitValue.value !== value) {
    fitSlider.setAttribute('aria-valuetext', value);
    fitValue.value = value;
  }
  const playLabel = fitFrame !== undefined ? 'Pause fit' : finished ? 'Replay fit' : 'Play fit';
  if (fitPlay.textContent !== playLabel) fitPlay.textContent = playLabel;
  fitPlay.disabled = fitSlider.disabled = !fitScene?.limit;
  fitReset.disabled = fitProgress === 0 && fitFrame === undefined;
  if (finished && fitScene) {
    const outcome = fitScene.limit === 1 ? 'Seated' : 'Blocked';
    fitResult.dataset.outcome = outcome.toLowerCase();
    const result = `${outcome}: ${formatFitNote(fitScene.result, lengthUnit)}`;
    if (fitResult.textContent !== result) message(fitResult, result);
  } else if (!fitResult.hidden) {
    message(fitResult, '');
  }
}

function stopFit(): void {
  if (fitFrame !== undefined) cancelAnimationFrame(fitFrame);
  fitFrame = undefined;
}

function setFitProgress(progress: number): void {
  fitProgress = Math.min(progress, fitScene?.limit ?? 0);
  viewer?.setFitProgress(fitProgress);
  renderFit();
}

function resetFit(): void {
  stopFit();
  setFitProgress(0);
}

function playFit(): void {
  if (!fitScene || !fitScene.limit) return;
  if (fitFrame !== undefined) {
    stopFit();
    renderFit();
    return;
  }
  if (fitProgress === fitScene.limit) setFitProgress(0);
  const { limit } = fitScene;
  const start = performance.now() - fitProgress * fitDuration;
  const advance = (now: number): void => {
    const progress = Math.max(0, (now - start) / fitDuration);
    fitFrame = progress < limit ? requestAnimationFrame(advance) : undefined;
    setFitProgress(progress);
  };
  fitFrame = requestAnimationFrame(advance);
  renderFit();
}

fitPlay.addEventListener('click', playFit);
fitReset.addEventListener('click', resetFit);
fitSlider.addEventListener('input', () => {
  stopFit();
  setFitProgress(fitSlider.valueAsNumber);
});
inspectToggle.addEventListener('click', () => {
  resetFit();
  inspectGeometry = !inspectGeometry;
  setAvailability();
  setPreviewOptions();
});

function updatePhysicsControls(state: typeof physicsState): void {
  physicsState = state;
  const dropActive = state !== 'off' && physicsTool === 'drop';
  const sandboxActive = state !== 'off' && physicsTool === 'sandbox';
  physicsToggle.textContent = !dropActive ? 'Drop test' : state === 'loading' ? 'Cancel drop' : 'Stop drop test';
  physicsToggle.setAttribute('aria-pressed', String(dropActive));
  physicsReset.hidden = !dropActive || state !== 'running';
  message(physicsStatus, !dropActive ? '' : state === 'loading' ? 'Preparing rigid-body preview…' : 'Drag the part, then release it.');
  element('physics-note').hidden = !dropActive || state !== 'running';
  sandboxToggle.textContent = sandboxActive ? 'Close sandbox' : 'Open physics sandbox';
  sandboxToggle.setAttribute('aria-pressed', String(sandboxActive));
  setAvailability();
  setPreviewOptions();
}

function stopPhysics(): void {
  if (physicsState === 'off') return;
  clearSandboxState();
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
  physicsTool = 'drop';
  message(physicsError, '');
  resetFit();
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

function clearSandboxState(): void {
  sandboxRequest?.abort();
  sandboxRequest = undefined;
  sandboxBalls = 0;
  measuredPeg = undefined;
  element('sandbox-suggestion').hidden = true;
  showPegHeight(undefined);
  message(sandboxError, '');
}

function renderPegControls(): void {
  element('peg-diameter-label').textContent = `Peg diameter (${lengthUnit})`;
  for (const [i, option] of Array.from(pegTarget.options).entries()) {
    option.textContent = `Cut ${i + 1} · ${formatLength(targets[i].diameter, lengthUnit)} ${lengthUnit}`;
  }
  const nominal = targets[pegTarget.selectedIndex]?.diameter;
  if (nominal === undefined) return;
  pegDiameter.min = lengthInput(nominal / 2, lengthUnit);
  pegDiameter.max = lengthInput(nominal * 1.5, lengthUnit);
  pegDiameter.value = pegDiameterMm === undefined ? '' : lengthInput(pegDiameterMm, lengthUnit);
}

function resetPegDiameter(): void {
  const nominal = targets[pegTarget.selectedIndex]?.diameter;
  pegDiameterMm = nominal === undefined ? undefined : nominal - Math.min(1, nominal * 0.2);
  renderPegControls();
}

function updatePegTargets(record: Design): void {
  targets = pegTargets(record);
  pegTarget.replaceChildren(...targets.map((_, i) => new Option('', String(i))));
  resetPegDiameter();
}

function showPegHeight(height: number | undefined): void {
  pegHeightMm = height;
  const value = height === undefined ? '' : lengthUnit === 'mm' ? height.toFixed(1) : formatLength(height, lengthUnit);
  message(pegResult, value ? `Peg bottom: ${value} ${lengthUnit} above the workbench.` : '');
}

function inputMillimeters(input: HTMLInputElement, min: number, max: number): number {
  const value = input.valueAsNumber;
  if (value === Number(input.min)) return min;
  if (value === Number(input.max)) return max;
  return millimeters(value, lengthUnit);
}

function sandboxFailed(detail: string): void {
  stopPhysics();
  message(physicsError, `Physics sandbox unavailable: ${detail}`);
}

sandboxToggle.addEventListener('click', () => {
  if (physicsState !== 'off') { stopPhysics(); return; }
  if (!viewer || previewState !== 'ready') return;
  physicsTool = 'sandbox';
  resetFit();
  message(physicsError, '');
  message(sandboxStatus, 'Preparing Rapier…');
  updatePhysicsControls('loading');
  try {
    viewer.startSandbox(() => {
      updatePhysicsControls('running');
      message(sandboxStatus, 'Ready for test objects.');
    }, (moving) => {
      message(sandboxStatus, moving ? 'Objects moving…' : 'At rest. Drag an object to move it again.');
      const height = moving || measuredPeg === undefined ? undefined : viewer?.sandboxBottom(measuredPeg);
      showPegHeight(height);
    }, sandboxFailed);
  } catch (error) {
    sandboxFailed(errorText(error));
  }
});

pegTarget.addEventListener('change', resetPegDiameter);
pegDiameter.addEventListener('input', () => {
  if (!pegDiameter.validity.valid) {
    pegDiameterMm = undefined;
    return;
  }
  const nominal = targets[pegTarget.selectedIndex].diameter;
  pegDiameterMm = inputMillimeters(pegDiameter, nominal / 2, nominal * 1.5);
});
element('peg-drop').addEventListener('click', () => {
  if (physicsState !== 'running' || !pegDiameter.reportValidity() || pegDiameterMm === undefined) return;
  const index = pegTarget.selectedIndex;
  measuredPeg = index + 1;
  showPegHeight(undefined);
  viewer?.sandboxPeg(measuredPeg, targets[index], pegDiameterMm);
});
sandboxBall.addEventListener('click', () => {
  viewer?.sandboxBall(-++sandboxBalls);
  setAvailability();
});
element('sandbox-reset').addEventListener('click', () => {
  clearSandboxState();
  viewer?.resetSandbox();
  message(sandboxStatus, 'Ready for test objects.');
  setAvailability();
});

sandboxGenerate.addEventListener('click', async () => {
  if (!design || !viewer || sandboxRequest) return;
  const request = new AbortController();
  sandboxRequest = request;
  message(sandboxError, '');
  message(sandboxStatus, 'Planning test scene…');
  setAvailability();
  try {
    const scene = await api.sandbox(design.revision, sandboxGoal.value.trim(), request.signal, sandboxModel.value || undefined);
    if (sandboxRequest !== request) return;
    sandboxBalls = 0;
    measuredPeg = undefined;
    showPegHeight(undefined);
    viewer.resetSandbox();
    viewer.sandboxSuggested(scene.props);
    element('sandbox-title').textContent = scene.title;
    element('sandbox-instructions').textContent = scene.instructions;
    element('sandbox-suggestion').hidden = false;
  } catch (error) {
    if (sandboxRequest === request) {
      message(sandboxStatus, '');
      message(sandboxError, errorText(error));
    }
  } finally {
    if (sandboxRequest === request) {
      sandboxRequest = undefined;
      setAvailability();
    }
  }
});
cameraButtons[0].addEventListener('click', () => viewer?.reset());
cameraButtons[1].addEventListener('click', () => viewer?.zoom(1.23));
cameraButtons[2].addEventListener('click', () => viewer?.zoom(1 / 1.23));

function showParameterValue(row: ParameterRow, mm: number): void {
  row.number.value = lengthInput(mm, lengthUnit);
  row.input.setAttribute('aria-valuetext', `${formatLength(mm, lengthUnit)} ${lengthUnit}`);
}

function createParameterRow(key: string): ParameterRow {
  const root = document.createElement('div');
  root.className = 'parameter-row';
  const heading = document.createElement('div');
  heading.className = 'parameter-heading';
  const label = document.createElement('label');
  const input = document.createElement('input');
  const measure = document.createElement('span');
  measure.className = 'parameter-measure';
  const number = document.createElement('input');
  number.type = 'number';
  number.required = true;
  number.step = 'any';
  const unit = document.createElement('span');
  unit.setAttribute('aria-hidden', 'true');
  measure.append(number, unit);
  input.type = 'range';
  input.name = key;
  input.dataset.parameter = key;
  heading.append(label, measure);
  root.append(heading, input);
  const row = { root, label, input, number, unit };
  input.addEventListener('input', () => {
    const parameter = design?.parameters.find((item) => item.key === key);
    if (!parameter || promptBusy) return;
    const value = input.valueAsNumber;
    showParameterValue(row, value);
    stageResize(parameter, value);
  });
  number.addEventListener('change', () => {
    const parameter = design?.parameters.find((item) => item.key === key);
    if (!parameter || promptBusy || !number.reportValidity()) return;
    const previous = drafts.get(key) ?? parameter.value;
    if (number.value === lengthInput(previous, lengthUnit)) return;
    const value = inputMillimeters(number, parameter.min, parameter.max);
    input.value = String(value);
    showParameterValue(row, value);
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
    const value = drafts.get(parameter.key) ?? parameter.value;
    row.input.value = String(value);
    row.number.min = lengthInput(parameter.min, lengthUnit);
    row.number.max = lengthInput(parameter.max, lengthUnit);
    row.number.setAttribute('aria-label', `${parameter.label} value (${lengthUnit})`);
    row.unit.textContent = lengthUnit;
    showParameterValue(row, value);
  });
  message(element('parameters-empty'), values.length ? '' : 'Custom plans have no sliders. Revise by prompt with a model connected, or submit an updated plan from OpenCode.');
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

function renderExtents(dimensions: Design['dimensions']): void {
  const extents = element('model-dimensions');
  extents.setAttribute('aria-label', `Model extents in ${lengthUnit === 'mm' ? 'millimeters' : 'inches'}`);
  extents.replaceChildren(...dimensions.map((value, index) => {
    const item = document.createElement('div');
    const axis = document.createElement('dt');
    axis.textContent = 'XYZ'[index];
    const length = document.createElement('dd');
    length.textContent = `${formatLength(value, lengthUnit)} ${lengthUnit}`;
    item.append(axis, length);
    return item;
  }));
}

function renderExports(record: Design): void {
  element('exports-empty').hidden = true;
  element('exports').hidden = false;
  renderBedFit();
  renderExtents(record.dimensions);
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
  message(physicsError, '');
  fitScene = undefined;
  resetFit();
  inspectGeometry = false;
  const version = ++previewVersion;
  if (!viewer) {
    setPreviewState('error', 'Preview unavailable', viewerUnavailable);
    return;
  }
  setPreviewState('loading', 'Loading model…');
  setPreviewOptions();
  try {
    await viewer.show(record, reset);
    if (version === previewVersion) {
      fitScene = viewer.fitScene;
      fitTitle.textContent = fitScene?.title ?? '';
      fitInstructions.textContent = formatFitNote(fitScene?.instructions ?? '', lengthUnit);
      renderFit();
      setPreviewOptions();
      setPreviewState('ready', 'Model ready');
    }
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
  renderPromptHint();
  renderParameters(record.parameters);
  renderParts(record);
  renderExports(record);
  updatePegTargets(record);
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

async function submitPrompt(text: string, startFresh = false): Promise<void> {
  if (!text || promptBusy) return;
  const model = startFresh ? undefined : designModel.value || undefined;
  const errorNode = element('design-error');
  message(errorNode, '');
  setPromptBusy(true, design && !startFresh ? 'Revising…' : 'Generating…');
  const userMessage = appendMessage('user', text);
  try {
    if (!(await saveParameters())) {
      throw new Error('The dimension changes could not be saved. Correct or retry them in Editor before continuing.');
    }
    const previous = startFresh ? undefined : design;
    if (!design) setPreviewState('loading', 'Generating design…');
    const record = await api.design(text, previous?.revision, model);
    showDesign(record, !previous || previous.kind !== record.kind);
    appendMessage('assistant', record.summary, record.name);
    if (!startFresh) prompt.value = '';
    revealWorkspace();
  } catch (error) {
    userMessage.remove();
    chat.hidden = !chat.childElementCount;
    message(errorNode, errorText(error));
    if (!design) setPreviewState('empty', 'No model');
  } finally {
    setPromptBusy(false);
  }
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  void submitPrompt(prompt.value.trim());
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
      button.addEventListener('click', () => { void submitPrompt(example.prompt, true); });
      return button;
    }));
    message(status, examples.length ? '' : 'No starter prompts are available.');
  } catch (error) {
    message(status, `Could not load starter prompts: ${errorText(error)}`);
  }
}

function configureModelPicker(select: HTMLSelectElement, defaultModel: string, models: ModelChoice[]): void {
  select.replaceChildren(new Option(`Deployment default — ${defaultModel}`, ''));
  const groups = new Map<string, HTMLOptGroupElement>();
  for (const { id, provider } of models) {
    let group = groups.get(provider);
    if (!group) {
      group = document.createElement('optgroup');
      group.label = provider;
      groups.set(provider, group);
      select.append(group);
    }
    group.append(new Option(id, id));
  }
  const key = `open3dmodeling:${select.id}`;
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null) {
      if (models.some(({ id }) => id === saved)) select.value = saved;
      else localStorage.removeItem(key);
    }
  } catch {
    // Selection still works when browser storage is blocked.
  }
  select.addEventListener('change', () => {
    try {
      if (select.value) localStorage.setItem(key, select.value);
      else localStorage.removeItem(key);
    } catch {
      // Selection still works when browser storage is blocked.
    }
  });
}

async function loadModels(): Promise<void> {
  const status = element('prompt-engine');
  const sandboxModelStatus = element('sandbox-model-status');
  try {
    const catalog = await api.models();
    if (catalog.backend === 'openrouter') {
      configureModelPicker(designModel, catalog.defaults.design, catalog.models);
      configureModelPicker(sandboxModel, catalog.defaults.sandbox, catalog.models);
      modelsConfigured = true;
      status.textContent = 'OpenRouter is configured for CAD design and fit planning. Starter parts run locally.';
    } else {
      status.textContent = 'Built-in prompts only. Choose a starter part, or use OpenCode via MCP for custom plans.';
      sandboxModelStatus.textContent = 'Built-in tests only. Model-generated tests require OpenRouter.';
    }
    setAvailability();
  } catch {
    status.textContent = 'Could not load model choices. You can still submit a design without choosing a model.';
    sandboxModelStatus.textContent = 'Could not load model choices. You can still run built-in tests.';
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

function renderPromptHint(): void {
  element('prompt-hint').textContent = design ? `Continues this design · ${lengthUnit}` : `Include sizes in ${lengthUnit}`;
}

function renderUnits(): void {
  unitsSwitch.value = lengthUnit;
  renderPromptHint();
  for (const option of bedSize.options) {
    const size = formatLength(Number(option.value), lengthUnit);
    option.textContent = `${size} × ${size} ${lengthUnit}`;
  }
  renderPegControls();
  showPegHeight(pegHeightMm);
  if (fitScene) {
    fitInstructions.textContent = formatFitNote(fitScene.instructions, lengthUnit);
    renderFit();
  }
  if (design) {
    renderParameters(design.parameters);
    renderExtents(design.dimensions);
  }
}

unitsSwitch.addEventListener('change', () => {
  lengthUnit = unitsSwitch.value === 'in' ? 'in' : 'mm';
  try { localStorage.setItem(unitsKey, lengthUnit); }
  catch { /* The preference still applies for this page. */ }
  renderUnits();
});
renderUnits();
setPreviewOptions();
void loadExamples();
void loadModels();
const revision = new URLSearchParams(window.location.search).get('revision');
if (revision) void restoreRevision(revision);
