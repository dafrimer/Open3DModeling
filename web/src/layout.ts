const icon = (path: string, size = 18) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;

const cube = '<path d="m12 2.8 8 4.6v9.2l-8 4.6-8-4.6V7.4l8-4.6Z"/><path d="m4 7.4 8 4.6 8-4.6M12 12v9.2"/>';
const sliders = '<path d="M4 6h5m4 0h7M4 12h10m4 0h2M4 18h3m4 0h9"/><circle cx="11" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>';
const layers = '<path d="m12 4 9 5-9 5-9-5 9-5ZM3 13l9 5 9-5M3 17l9 5 9-5"/>';
const download = '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>';
const spark = '<path d="M12 3c0 5-4 9-9 9 5 0 9 4 9 9 0-5 4-9 9-9-5 0-9-4-9-9Z"/>';
const upRight = '<path d="M6 18 18 6M7 6h11v11"/>';

export const downloadIcon = icon(download, 17);
export const exampleIcon = icon(upRight, 13);

export const layout = `
  <header class="topbar">
    <div class="brand">
      <span class="brand-mark">${icon(cube, 22)}</span>
      <div><strong>Open3DModeling</strong><span>Prompt-to-CAD workspace</span></div>
    </div>
    <nav class="mode-nav" aria-label="Workspace mode">
      <div class="mode-tabs" role="tablist" aria-label="Workspace mode">
        <button id="tab-editor" type="button" role="tab" aria-selected="true" aria-controls="editor-panel" data-mode="editor">${icon(sliders, 16)} Editor</button>
        <button id="tab-try" type="button" role="tab" aria-selected="false" aria-controls="try-panel" tabindex="-1" data-mode="try">${icon(layers, 16)} Try it</button>
        <button id="tab-build" type="button" role="tab" aria-selected="false" aria-controls="build-panel" tabindex="-1" data-mode="build">${icon(download, 16)} Build it</button>
      </div>
    </nav>
    <div class="units-switch">
      <select id="measurement-units" aria-label="Measurement units">
        <option value="mm">Metric (mm)</option>
        <option value="in">Imperial (in)</option>
      </select>
    </div>
  </header>
  <main class="layout">
    <aside class="conversation" aria-labelledby="conversation-heading">
      <div class="rail-header">
        <p class="eyebrow">Design assistant</p>
        <h1 id="conversation-heading">From prompt to part</h1>
        <p id="prompt-engine" role="status">Checking what this studio can build…</p>
      </div>
      <div id="conversation-log" class="conversation-log" role="log" aria-label="Design conversation" hidden></div>
      <div class="rail-bottom">
        <section class="examples-section" aria-labelledby="examples-heading">
          <h2 id="examples-heading">Starter prompts</h2>
          <div id="examples" class="examples-list" aria-live="polite"></div>
          <p id="examples-status" class="inline-status" role="status">Loading starter prompts…</p>
        </section>
        <form id="design-form" class="composer">
          <label for="prompt" class="eyebrow">Design prompt</label>
          <div class="prompt-field">
            <textarea id="prompt" name="prompt" rows="3" maxlength="600" required placeholder="Describe a part to make…"></textarea>
            <div class="prompt-footer">
              <span id="prompt-hint">Include sizes in mm</span>
              <button id="submit-prompt" class="submit-button" type="submit"><span id="submit-label">Generate</span>${icon('<path d="M4 12h15m-6-6 6 6-6 6"/>', 16)}</button>
            </div>
          </div>
          <div id="design-model-field" class="model-picker" hidden>
            <label for="design-model">CAD model</label>
            <select id="design-model" disabled></select>
          </div>
          <p id="design-error" class="inline-error" role="alert" hidden></p>
        </form>
      </div>
    </aside>
    <section id="workspace" class="workspace" aria-label="Model workspace">
      <div class="stage">
        <div id="viewport" class="viewport" data-model-state="empty"></div>
        <div class="canvas-header">
          <div class="canvas-title">
            <span class="canvas-logo">${icon(cube, 19)}</span>
            <div><p class="eyebrow">Model viewport</p><h2 id="design-title">Untitled design</h2></div>
          </div>
          <span id="model-status" class="badge" role="status">No model</span>
        </div>
        <div class="canvas-message-area">
          <div id="canvas-empty" class="canvas-message">
            <span class="empty-icon">${icon(cube, 35)}</span>
            <p class="eyebrow">3D workspace</p>
            <h2>Your model will appear here</h2>
            <p>Start with a prompt to generate a design you can orbit, inspect, and export.</p>
          </div>
          <div id="canvas-loading" class="canvas-message canvas-loading" hidden><span class="spinner" aria-hidden="true"></span><p id="canvas-loading-label">Loading model…</p></div>
          <div id="canvas-error" class="canvas-message canvas-error" role="alert" hidden></div>
        </div>
        <div class="view-footer">
          <div class="view-controls" role="group" aria-label="Camera controls">
            <button type="button" id="reset-view" aria-label="Reset view" title="Reset view" disabled>${icon('<path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/><circle cx="12" cy="12" r="3"/>', 17)}</button>
            <button type="button" id="zoom-out" aria-label="Zoom out" title="Zoom out" disabled>${icon('<path d="M5 12h14"/>', 17)}</button>
            <button type="button" id="zoom-in" aria-label="Zoom in" title="Zoom in" disabled>${icon('<path d="M5 12h14m-7-7v14"/>', 17)}</button>
          </div>
          <p class="viewport-hint">Drag to orbit <span>·</span> Scroll to zoom</p>
        </div>
      </div>
      <aside class="inspector" aria-label="Model inspector">
        <section id="editor-panel" role="tabpanel" aria-labelledby="tab-editor" tabindex="0">
          <div class="inspector-header"><span class="section-icon">${icon(sliders, 18)}</span><div><h2>Dimensions</h2><p>Adjust the design in place.</p></div></div>
          <p id="parameters-empty" class="empty-panel">Generate a design to edit its dimensions.</p>
          <div id="parameters" class="parameter-list"></div>
          <p id="parameter-status" class="inline-status" role="status" hidden></p>
          <p id="parameter-error" class="inline-error" role="alert" hidden></p>
          <button type="button" id="retry-parameters" class="text-button" hidden>Retry adjustment</button>
          <div class="parts-section">
            <div class="parts-header"><h2>Parts</h2><span id="part-count" class="badge">0</span></div>
            <p id="parts-empty" class="empty-panel">The model’s parts and fit references will be listed here.</p>
            <ul id="parts" class="part-list" aria-label="Model parts"></ul>
          </div>
        </section>
        <section id="try-panel" role="tabpanel" aria-labelledby="tab-try" tabindex="0" hidden>
          <div class="inspector-header"><span class="section-icon">${icon(layers, 18)}</span><div><h2>Try the design</h2><p>Test how the part fits and moves.</p></div></div>
          <div id="try-empty" class="empty-panel">
            <p>Generate a design before trying it.</p>
            <button type="button" class="text-button" data-generate-design>Go to design prompt</button>
          </div>
          <fieldset id="preview-controls" class="preview-controls" disabled hidden>
            <legend class="sr-only">Preview controls</legend>
            <div class="try-actions">
              <button type="button" class="action-button" id="sandbox-toggle" aria-pressed="false" aria-controls="sandbox-controls">Open physics sandbox</button>
            </div>
            <div id="sandbox-controls" class="fit-scene" hidden>
              <h3>Physics sandbox</h3>
              <p class="control-note">The part stays fixed. Drag and release the test objects; they collide with the CAD surface, including holes. Drag empty space to orbit.</p>
              <div id="sandbox-pegs" class="preview-controls" hidden>
                <label class="bed-size">Hole target <select id="peg-target"></select></label>
                <label class="bed-size"><span id="peg-diameter-label">Peg diameter (mm)</span><input id="peg-diameter" type="number" step="any" required /></label>
                <button type="button" class="action-button" id="peg-drop">Drop test peg</button>
              </div>
              <div class="try-actions">
                <button type="button" class="action-button" id="sandbox-ball">Add ball</button>
                <button type="button" class="text-button" id="sandbox-reset">Reset sandbox</button>
              </div>
              <p id="sandbox-status" class="control-note" role="status" hidden></p>
              <p id="peg-result" class="control-note" role="status" hidden></p>
              <div id="sandbox-ai" class="preview-controls" hidden>
                <label class="bed-size">Test goal (optional) <input id="sandbox-goal" maxlength="240" placeholder="Check whether a pen fits" /></label>
                <div class="model-picker">
                  <label for="sandbox-model">Fit planner model</label>
                  <select id="sandbox-model" disabled></select>
                </div>
                <button type="button" class="action-button" id="sandbox-generate">Generate test scene</button>
                <p class="control-note">This sends the design and goal through OpenRouter. Collisions run locally.</p>
              </div>
              <p id="sandbox-model-status" class="control-note" role="status" hidden>Checking whether model-generated tests are configured…</p>
              <div id="sandbox-suggestion" class="preview-controls" hidden>
                <h3 id="sandbox-title"></h3>
                <p id="sandbox-instructions" class="control-note"></p>
              </div>
              <p id="sandbox-error" class="inline-error" role="alert" hidden></p>
              <p class="control-note">Rigid, approximate contact. No strength or flex prediction.</p>
            </div>
            <div id="fit-scene" class="fit-scene" hidden>
              <div>
                <p class="eyebrow">Fit scene</p>
                <h3 id="fit-title"></h3>
              </div>
              <p id="fit-instructions" class="control-note"></p>
              <div class="try-actions">
                <button type="button" class="action-button fit-play" id="fit-play">Play fit</button>
                <button type="button" class="text-button" id="fit-reset" disabled>Reset fit</button>
              </div>
              <div class="parameter-row fit-scrubber">
                <div class="parameter-heading"><label for="fit-progress">Fit progress</label><output id="fit-progress-value" for="fit-progress" aria-live="off">0%</output></div>
                <input id="fit-progress" type="range" min="0" max="1" step="any" value="0" aria-valuetext="0%" aria-describedby="fit-instructions" />
              </div>
              <p id="fit-result" class="fit-result" role="status" hidden></p>
              <p class="control-note">Rigid fit only. This does not predict flex, stress, or load capacity.</p>
            </div>
            <p id="fit-unavailable" class="empty-panel" hidden>No guided installation scene for this revision. Use the physics sandbox to test objects against it.</p>
            <div class="try-actions">
              <button type="button" class="action-button" id="inspect-toggle" aria-controls="fit-controls fit-scene" hidden>Inspect geometry</button>
              <button type="button" class="action-button" id="physics-toggle" aria-pressed="false">Drop test</button>
              <button type="button" class="text-button" id="physics-reset" hidden>Reset drop</button>
            </div>
            <p id="physics-status" class="control-note" role="status" hidden></p>
            <p id="physics-note" class="control-note" hidden>Approximate collisions only. The preview does not model flex or stress.</p>
            <p id="physics-error" class="inline-error" role="alert" hidden></p>
            <fieldset id="fit-controls" class="preview-controls">
              <legend class="sr-only">Geometry inspection</legend>
              <div class="parameter-row">
                <div class="parameter-heading"><label for="section-slider">Section height</label><output id="section-value" for="section-slider">Full model</output></div>
                <input id="section-slider" type="range" min="0" max="100" step="1" value="100" aria-describedby="section-description" />
                <p id="section-description" class="control-note">Clips geometry above the selected height.</p>
              </div>
              <label class="check-row"><input type="checkbox" id="explode-toggle" /><span>Exploded view</span></label>
              <label class="check-row"><input type="checkbox" id="references-toggle" /><span>Hide fit references</span></label>
            </fieldset>
          </fieldset>
          <p class="panel-note">Preview changes do not modify the design or exported files.</p>
        </section>
        <section id="build-panel" role="tabpanel" aria-labelledby="tab-build" tabindex="0" hidden>
          <div class="inspector-header"><span class="section-icon">${icon(download, 18)}</span><div><h2>Prepare to print</h2><p>Check the footprint and download files.</p></div></div>
          <div id="exports-empty" class="empty-panel">
            <p>Generate a design to see its size and download files.</p>
            <button type="button" class="text-button" data-generate-design>Go to design prompt</button>
          </div>
          <div id="exports" hidden>
            <label class="bed-size">Print bed size
              <select id="bed-size">
                <option value="80">80 × 80 mm</option>
                <option value="120">120 × 120 mm</option>
                <option value="180">180 × 180 mm</option>
                <option value="220" selected>220 × 220 mm</option>
                <option value="256">256 × 256 mm</option>
              </select>
            </label>
            <p id="bed-fit" class="fit-status" role="status"></p>
            <h3 class="eyebrow">Model extents</h3>
            <dl id="model-dimensions" class="dimensions" aria-label="Model extents in millimeters"></dl>
            <div id="export-links" class="export-links" aria-label="Export formats"></div>
            <p id="export-error" class="inline-error" role="alert" hidden></p>
            <p class="panel-note">Bed size is a preview only. Exports exclude fit references. Set the printer, orientation, and supports in your slicer.</p>
          </div>
        </section>
      </aside>
    </section>
  </main>
`;

export const assistantIcon = icon(spark, 16);
export const partIcon = icon(cube, 16);
export const referenceIcon = icon(layers, 16);
