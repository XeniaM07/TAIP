import assert from 'node:assert/strict';
import test from 'node:test';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

test('New session opens a blank, focused workspace every time', { timeout: 45000 }, async (t) => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 }, logLevel: 'error' });
  t.after(() => server.close());
  await server.listen();
  const origin = new URL(server.resolvedUrls.local[0]).origin;
  const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);

  const created = [];
  const unexpected = [];
  const model = 'gemini-mock';
  await page.route('**/*', (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === origin) {
      if (!url.pathname.startsWith('/api/')) return route.continue();
      if (request.method() === 'GET' && url.pathname === '/api/runtime') {
        return route.fulfill({ json: { mode: 'mock', models: [{ model_id: model }], demo_prompt: 'Demo description' } });
      }
      if (request.method() === 'POST' && url.pathname === '/api/sessions') {
        const { prompt } = request.postDataJSON();
        created.push(prompt);
        return route.fulfill({ status: 201, json: {
          session_id: 'prior-session', problem: { prompt }, models: { [model]: { status: 'PENDING' } },
        } });
      }
    }
    unexpected.push(request.method() + ' ' + url.pathname);
    return route.abort();
  });

  const newSession = page.getByRole('button', { name: 'New session', exact: true });
  const create = page.getByRole('button', { name: 'Create session', exact: true });
  const description = page.getByRole('textbox', { name: 'Describe your timetable' });
  async function startFresh() {
    await newSession.click();
    await page.waitForURL(origin + '/#requirements');
    await page.getByRole('button', { name: 'Use demo prompt' }).waitFor();
    await description.and(page.locator(':focus')).waitFor();
    assert.equal(await description.inputValue(), '');
    assert.equal(await create.isDisabled(), true);
  }

  await page.goto(origin);
  await page.getByRole('heading', { name: 'This week’s lessons' }).waitFor();
  await startFresh();
  const oldPrompt = 'Schedule chemistry for class 11B in room 301.';
  await description.fill(oldPrompt);
  await create.click();
  await page.getByRole('heading', { name: 'Model workspace' }).waitFor();
  await page.getByText('Original prompt', { exact: true }).click();
  await page.getByText(oldPrompt, { exact: true }).waitFor();

  await startFresh();
  await description.fill('Unsaved timetable description');
  await startFresh();
  await page.getByRole('link', { name: 'Timetable', exact: true }).click();
  await page.getByRole('heading', { name: 'No timetable yet' }).waitFor();
  await page.getByRole('link', { name: 'Compare models', exact: true }).click();
  await page.getByRole('button', { name: 'Start a session' }).waitFor();
  await page.getByRole('link', { name: 'Requirements', exact: true }).click();
  assert.equal(await description.inputValue(), '');
  assert.equal(await page.getByText(oldPrompt, { exact: true }).count(), 0);
  assert.deepEqual(created, [oldPrompt]);
  assert.deepEqual(unexpected, []);
});
