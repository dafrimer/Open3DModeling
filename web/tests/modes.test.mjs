import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chromium } from 'playwright';

const base = process.env.STUDIO_URL ?? 'http://127.0.0.1:8000';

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
    await page.goto(base);
    await run(page);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

async function generate(page, text) {
  await page.getByLabel('Design prompt').fill(text);
  const response = page.waitForResponse((response) => response.url().endsWith('/api/design') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Generate', exact: true }).click();
  const result = await response;
  assert.equal(result.status(), 201, await result.text());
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
    for (const tab of [tryTab, buildTab]) {
      await tab.tap();
      await nextPaint(page);
      assert(await isOnScreen(goToPrompt), 'empty state must be reachable without manually scrolling');
    }
    await goToPrompt.tap();
    assert.equal(await page.evaluate(() => document.activeElement?.id), 'prompt');
    await page.getByText('Built-in prompts only.', { exact: false }).waitFor();
    await page.getByRole('button', { name: 'Drywall patch clip', exact: true }).tap();
    await page.getByRole('status').filter({ hasText: /^Model ready$/ }).waitFor();
    assert(await isOnScreen(page.getByLabel('Print bed size')));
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

test('exports remain usable without WebGL', async () => {
  await usingBrowser({ noWebGL: true }, async (page) => {
    await generate(page, 'build a drywall patch clip');
    await page.getByRole('status').filter({ hasText: /^Preview unavailable$/ }).waitFor();
    await page.getByRole('tab', { name: 'Build it' }).click();
    await download(page, 'STEP', 'drywall-clip.step');
  });
});
