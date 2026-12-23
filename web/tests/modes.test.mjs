import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chromium } from 'playwright';

const base = process.env.STUDIO_URL ?? 'http://127.0.0.1:8000';
const catalog = {
  backend: 'openrouter',
  models: [
    { id: 'anthropic/claude-sonnet-4.5', provider: 'anthropic' },
    { id: 'openai/gpt-5-mini', provider: 'openai' },
  ],
  defaults: { design: 'anthropic/claude-sonnet-4.5', sandbox: 'openai/gpt-5-mini' },
};

async function usingBrowser(options, run) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
    args: ['--enable-unsafe-swiftshader', ...(options.noWebGL ? ['--disable-webgl'] : [])],
  });
  try {
    const page = await browser.newPage({
      viewport: options.mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 },
      isMobile: !!options.mobile,
      hasTouch: !!options.mobile,
    });
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    if (options.models) await page.route('**/api/models', (route) => route.fulfill({ json: options.models }));
    await page.goto(base);
    await run(page);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

const isDesignPost = (request) => request.url().endsWith('/api/design') && request.method() === 'POST';

async function generate(page, text, action = 'Generate') {
  await page.getByLabel('Design prompt').fill(text);
  const response = page.waitForResponse((response) => isDesignPost(response.request()));
  await page.getByRole('button', { name: action, exact: true }).click();
  const result = await response;
  assert.equal(result.status(), 201, await result.text());
  return result;
}

async function nextPaint(page) {
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

async function previewImage(canvas) {
  const { x, y, width, height } = await canvas.boundingBox();
  // The inspector and viewport toolbar are DOM overlays, not rendered model pixels.
  return canvas.page().screenshot({
    clip: { x: Math.ceil(x), y: Math.ceil(y) + 72, width: Math.floor(width * .69), height: Math.floor(height) - 145 },
    animations: 'disabled',
  });
}

async function isOnScreen(locator) {
  return locator.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    return rect.height > 0 && rect.top >= 0 && rect.bottom <= window.innerHeight;
  });
}

async function download(page, format, filename) {
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: `Download ${format}` }).click(),
  ]);
  assert.equal(await file.failure(), null);
  assert.equal(file.suggestedFilename(), filename);
}

test('mobile tabs reveal empty instructions and the finished workflow', async () => {
  await usingBrowser({ mobile: true }, async (page) => {
    const tryTab = page.getByRole('tab', { name: 'Try it' });
    const buildTab = page.getByRole('tab', { name: 'Build it' });
    const goToPrompt = page.getByRole('button', { name: 'Go to design prompt' });
    const units = page.getByLabel('Measurement units', { exact: true });
    assert(await isOnScreen(units));
    await units.selectOption('in');
    for (const tab of [tryTab, buildTab]) {
      await tab.tap();
      await nextPaint(page);
      assert(await isOnScreen(goToPrompt), 'empty state must be reachable without manually scrolling');
    }
    await goToPrompt.tap();
    assert.equal(await page.evaluate(() => document.activeElement?.id), 'prompt');
    await page.getByText('Built-in prompts only.', { exact: false }).waitFor();
    assert(!(await page.getByLabel('CAD model', { exact: true }).isVisible()));
    const [starter] = await Promise.all([
      page.waitForRequest(isDesignPost),
      page.getByRole('button', { name: 'Drywall patch clip', exact: true }).tap(),
    ]);
    assert(!Object.hasOwn(starter.postDataJSON(), 'model'));
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    assert(await isOnScreen(page.getByLabel('Print bed size')));
    assert.match(await page.getByLabel('Print bed size').locator('option:checked').textContent(), / in$/);
    await tryTab.tap();
    await nextPaint(page);
    assert(await isOnScreen(page.getByRole('button', { name: 'Play fit', exact: true })));
    assert(await isOnScreen(page.getByLabel('Fit progress')));
    await page.getByRole('button', { name: 'Inspect geometry', exact: true }).tap();
    assert(await page.getByLabel('Section height').isEnabled());
    await buildTab.tap();
    await nextPaint(page);
    assert(await isOnScreen(page.getByRole('link', { name: 'Download STEP' })));
    await download(page, '3MF', 'drywall-clip.3mf');
  });
});

test('CAD model overrides survive reload, but defaults and starter parts omit the model', async () => {
  await usingBrowser({ models: catalog }, async (page) => {
    const cad = page.getByLabel('CAD model', { exact: true });
    await cad.waitFor();
    assert.equal(await cad.locator('option:checked').textContent(), `Deployment default — ${catalog.defaults.design}`);
    const prompt = 'build a drywall patch clip';
    const initial = await generate(page, prompt);
    assert.deepEqual(initial.request().postDataJSON(), { prompt });
    const record = await initial.json();
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    await cad.selectOption(catalog.defaults.sandbox);
    await page.reload();
    await cad.waitFor();
    assert.equal(await cad.inputValue(), catalog.defaults.sandbox);
    await page.route('**/api/design', (route) => route.fulfill({ status: 201, json: record }));
    const revision = await generate(page, prompt, 'Revise');
    assert.deepEqual(revision.request().postDataJSON(), { prompt, revision: record.revision, model: catalog.defaults.sandbox });
    await page.getByRole('button', { name: 'Revise', exact: true }).waitFor();
    const [starter] = await Promise.all([
      page.waitForResponse((response) => isDesignPost(response.request())),
      page.getByRole('button', { name: 'Drywall patch clip', exact: true }).click(),
    ]);
    const starterBody = starter.request().postDataJSON();
    assert(!Object.hasOwn(starterBody, 'model'));
    assert(!Object.hasOwn(starterBody, 'revision'));
  });
});

test('measurement units persist, and imperial dimension edits save canonical millimeters', async () => {
  await usingBrowser({}, async (page) => {
    const first = await (await generate(page, 'build a drywall patch clip')).json();
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    const row = () => page.getByLabel('Drywall thickness value (in)', { exact: true });
    const units = page.getByLabel('Measurement units', { exact: true });
    assert.equal(await units.inputValue(), 'mm');
    const patches = [];
    page.on('request', (request) => { if (request.method() === 'PATCH') patches.push(request.postDataJSON()); });
    await units.selectOption('in');
    assert.equal(await row().inputValue(), '0.5');
    await page.getByRole('tab', { name: 'Build it' }).click();
    const bed = page.getByLabel('Print bed size');
    await bed.selectOption('80');
    assert.match(await bed.locator('option:checked').textContent(), /^3\.1496 × 3\.1496 in$/);
    assert((await page.getByLabel('Model extents in inches').locator('dd').allTextContents()).every((value) => value.endsWith(' in')));
    await units.selectOption('mm');
    assert.equal(await bed.inputValue(), '80');
    assert.match(await bed.locator('option:checked').textContent(), /80 × 80 mm/);
    await units.selectOption('in');
    await page.reload();
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    assert.equal(await units.inputValue(), 'in');
    assert.equal(new URL(page.url()).searchParams.get('revision'), first.revision);
    assert.equal(patches.length, 0, 'switching units must not publish a revision');
    await row().fill('9');
    await row().press('Tab');
    assert.equal(await row().evaluate((input) => input.validity.rangeOverflow), true);
    await row().fill('0.625');
    const [saved] = await Promise.all([
      page.waitForResponse((response) => response.request().method() === 'PATCH'),
      row().press('Tab'),
    ]);
    assert.equal(saved.status(), 200, await saved.text());
    const revised = await saved.json();
    assert.equal(revised.parameters.find(({ key }) => key === 'board').value, 15.875);
    assert.deepEqual(patches, [{ parameters: { board: 15.875 } }]);
    await page.locator(`#viewport[data-revision="${revised.revision}"][data-model-state="ready"]`).waitFor();
    await page.getByRole('tab', { name: 'Try it' }).click();
    await page.getByLabel('Fit progress').press('End');
    const fit = page.getByRole('status').filter({ hasText: /^Seated:/ });
    await fit.waitFor();
    assert.match(await fit.textContent(), /0\.0197 in of clearance/);
    await units.selectOption('mm');
    assert.match(await fit.textContent(), /0\.5 mm of clearance/);
    assert.equal(new URL(page.url()).searchParams.get('revision'), revised.revision);
  });
});

test('fit, physics, and print modes change the rendered view and preserve CAD downloads', async () => {
  await usingBrowser({}, async (page) => {
    await generate(page, 'make a 90 mm wide right-angle mounting bracket');
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    const canvas = page.locator('#viewport canvas');
    await page.getByRole('tab', { name: 'Try it' }).click();
    const progress = page.getByLabel('Fit progress');
    await nextPaint(page);
    const staged = await previewImage(canvas);
    await progress.press('End');
    await page.getByRole('status').filter({ hasText: /^Seated:/ }).waitFor();
    assert.equal(Number(await progress.inputValue()), 1);
    await nextPaint(page);
    assert(!(await previewImage(canvas)).equals(staged), 'seating must change the rendered pose');
    await page.getByRole('button', { name: 'Reset fit' }).click();
    await nextPaint(page);
    assert((await previewImage(canvas)).equals(staged), 'reset must return the actual part to its staged pose');
    await page.getByRole('button', { name: 'Inspect geometry' }).click();
    const section = page.getByLabel('Section height');
    await nextPaint(page);
    const full = await previewImage(canvas);
    await section.press('Home');
    await nextPaint(page);
    assert(!(await previewImage(canvas)).equals(full), 'section control must affect the rendered model');
    await section.press('End');
    await page.getByRole('button', { name: 'Drop test', exact: true }).click();
    await page.getByRole('button', { name: 'Reset drop' }).waitFor();
    assert(!(await section.isVisible()), 'geometry controls must not affect the drop');
    const resting = page.getByText('Part at rest. Drag it to drop it again.', { exact: true });
    await resting.waitFor();
    await nextPaint(page);
    const floor = await previewImage(canvas);
    // Grab the front wall of the bracket in the default view, then lift it above the floor.
    await page.mouse.move(620, 487);
    await page.mouse.down();
    await page.mouse.move(590, 315, { steps: 10 });
    await resting.waitFor({ state: 'hidden' });
    await nextPaint(page);
    assert(!(await previewImage(canvas)).equals(floor), 'dragging must move the rendered solid');
    await page.mouse.up();
    await resting.waitFor();
    await page.getByRole('button', { name: 'Reset drop' }).click();
    await resting.waitFor({ state: 'hidden' });
    await resting.waitFor();
    await page.getByRole('button', { name: 'Stop drop test' }).click();
    assert(await section.isEnabled());
    await page.getByRole('tab', { name: 'Build it' }).click();
    await page.getByText('Fits this bed in the shown orientation.').waitFor();
    const largeBed = await previewImage(canvas);
    await page.getByLabel('Print bed size').selectOption('80');
    await page.getByText('Footprint exceeds this bed in the shown orientation.').waitFor();
    await nextPaint(page);
    assert(!(await previewImage(canvas)).equals(largeBed), 'changing the bed must rescale the part against the plate');
    for (const [format, extension] of [['STEP', 'step'], ['STL', 'stl'], ['3MF', '3mf']]) {
      await download(page, format, `mounting-bracket.${extension}`);
    }
    await page.getByRole('tab', { name: 'Try it' }).click();
    assert(await page.getByRole('button', { name: 'Drop test', exact: true }).isEnabled());
  });
});

test('the cable fit stops at rigid contact and scrubbing cannot force it to seat', async () => {
  await usingBrowser({}, async (page) => {
    await generate(page, 'make a snap-in cable clip');
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    const tryTab = page.getByRole('tab', { name: 'Try it' });
    await tryTab.click();
    const canvas = page.locator('#viewport canvas');
    const progress = page.getByLabel('Fit progress');
    const blocked = page.getByRole('status').filter({ hasText: /^Blocked:/ });
    await nextPaint(page);
    const staged = await previewImage(canvas);
    await page.getByRole('button', { name: 'Play fit', exact: true }).click();
    await blocked.waitFor();
    const contact = Number(await progress.inputValue());
    assert(contact > 0 && contact < 1, 'rigid interference must stop the cable short of seating');
    await nextPaint(page);
    const stopped = await previewImage(canvas);
    assert(!stopped.equals(staged), 'the cable must move to contact');
    await progress.press('End');
    assert.equal(Number(await progress.inputValue()), contact);
    await nextPaint(page);
    assert((await previewImage(canvas)).equals(stopped), 'scrubbing past contact must leave the cable at contact');
    await page.getByRole('button', { name: 'Replay fit' }).click();
    await page.getByRole('tab', { name: 'Editor' }).click();
    await tryTab.click();
    assert.equal(Number(await progress.inputValue()), 0);
    assert(!(await blocked.isVisible()), 're-entering Try it must start a fresh fit');
  });
});

async function makeOrganizer(page) {
  const box = (mode, origin, size) => ({ mode, shape: 'box', origin, size });
  const response = await page.request.post(`${base}/api/plan`, { data: {
    name: 'Desk organizer', fixture: null,
    operations: [box('add', [0, 0, 0], [96, 65, 36]), box('cut', [-1, -1, 13], [98, 39, 24]),
      box('cut', [4, 4, 4], [88, 30, 34]),
      ...[20, 48, 76].map((x) => ({ mode: 'cut', shape: 'cylinder_z', origin: [x - 6, 46, 4], size: [12, 12, 33] }))],
  } });
  assert.equal(response.status(), 201, await response.text());
  const record = await response.json();
  assert.equal(record.scene, undefined, 'this is an existing-style custom revision with no guided scene');
  await page.goto(`${base}/?revision=${record.revision}`);
  await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
  await page.getByRole('tab', { name: 'Try it' }).click();
  await page.getByRole('button', { name: 'Open physics sandbox' }).click();
  return record;
}

test('sandbox tests pen fit in the concave mesh without changing the saved CAD', async () => {
  await usingBrowser({}, async (page) => {
    const record = await makeOrganizer(page);
    await page.getByText('Built-in tests only.', { exact: false }).waitFor();
    assert(!(await page.getByLabel('Fit planner model', { exact: true }).isVisible()));
    assert(!(await page.getByRole('button', { name: 'Generate test scene' }).isVisible()));
    const target = page.getByLabel('Hole target');
    const diameter = page.getByLabel('Peg diameter (mm)');
    const drop = page.getByRole('button', { name: 'Drop test peg' });
    const result = page.getByRole('status').filter({ hasText: /^Peg bottom:/ });
    await target.selectOption({ label: 'Cut 2 · 12 mm' });
    assert.equal(await diameter.inputValue(), '11');
    await drop.click();
    await result.waitFor();
    const inserted = Number((await result.textContent()).match(/([\d.]+) mm/)[1]);
    assert(Math.abs(inserted - 4) < 1, `11 mm peg should reach the bottom, not rest on the rim: ${inserted} mm`);
    const units = page.getByLabel('Measurement units', { exact: true });
    await units.selectOption('in');
    assert.equal(await target.inputValue(), '1');
    assert.match(await target.locator('option:checked').textContent(), /0\.4724 in/);
    assert.match(await result.textContent(), / in above the workbench/);
    const inches = page.getByLabel('Peg diameter (in)');
    assert.equal(await inches.inputValue(), '0.433071');
    await inches.fill('0.55');
    await drop.click();
    await result.waitFor();
    const blocked = Number((await result.textContent()).match(/([\d.]+) in/)[1]);
    assert(Math.abs(blocked - 36 / 25.4) < 0.04, `0.55 in peg should stop at the rim: ${blocked} in`);
    await units.selectOption('mm');
    assert.equal(await diameter.inputValue(), '13.97');
    await page.getByRole('button', { name: 'Reset sandbox' }).click();
    await result.waitFor({ state: 'hidden' });
    await page.getByRole('button', { name: 'Add ball' }).click();
    await page.getByText('At rest. Drag an object to move it again.', { exact: true }).waitFor();
    await page.getByRole('tab', { name: 'Build it' }).click();
    await download(page, '3MF', 'custom.3mf');
    assert.equal(new URL(page.url()).searchParams.get('revision'), record.revision);
  });
});

test('a requested model scene adds test objects to the same physics sandbox', async () => {
  await usingBrowser({ models: catalog }, async (page) => {
    const requests = [];
    await page.route('**/api/design/*/sandbox', (route) => {
      requests.push(route.request().postDataJSON());
      return route.fulfill({ json: {
        title: 'Pen and eraser fit', instructions: 'Drop the peg into the left well and the box into the tray.',
        props: [{ shape: 'peg', position: [20 / 96, 0.2], size: [11, 11, 48] },
          { shape: 'box', position: [0.5, 0.7], size: [14, 8, 7] }],
      } });
    });
    await makeOrganizer(page);
    const fitModel = page.getByLabel('Fit planner model', { exact: true });
    await fitModel.waitFor();
    assert.equal(requests.length, 0, 'opening the sandbox must not make a paid call');
    assert.equal(await fitModel.locator('option:checked').textContent(), `Deployment default — ${catalog.defaults.sandbox}`);
    await page.getByLabel('CAD model', { exact: true }).selectOption(catalog.defaults.sandbox);
    await fitModel.selectOption(catalog.defaults.design);
    const canvas = page.locator('#viewport canvas');
    await nextPaint(page);
    const empty = await previewImage(canvas);
    const goal = 'Try a pen and a small eraser';
    await page.getByLabel('Test goal (optional)', { exact: true }).fill(goal);
    const generateScene = page.getByRole('button', { name: 'Generate test scene' });
    await generateScene.click();
    await page.getByRole('heading', { name: 'Pen and eraser fit' }).waitFor();
    await page.getByText('At rest. Drag an object to move it again.', { exact: true }).waitFor();
    await nextPaint(page);
    assert(!(await previewImage(canvas)).equals(empty), 'the planned props must render in the live scene');
    await fitModel.selectOption('');
    await Promise.all([
      page.waitForResponse((response) => response.url().endsWith('/sandbox') && response.request().method() === 'POST'),
      generateScene.click(),
    ]);
    assert.deepEqual(requests, [{ goal, model: catalog.defaults.design }, { goal }]);
  });
});

test('exports remain usable without WebGL', async () => {
  await usingBrowser({ noWebGL: true }, async (page) => {
    await generate(page, 'build a drywall patch clip');
    await page.getByRole('status').filter({ hasText: /^Preview unavailable$/ }).waitFor();
    await page.getByRole('tab', { name: 'Build it' }).click();
    await download(page, 'STEP', 'drywall-clip.step');
  });
});
