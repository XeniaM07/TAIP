import assert from 'node:assert/strict';
import test from 'node:test';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

test('bulk extraction skips failed and cooling models and cached work resumes without a usage refresh', { timeout: 45000 }, async (t) => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 }, logLevel: 'error' });
  t.after(() => server.close());
  await server.listen();
  const origin = new URL(server.resolvedUrls.local[0]).origin;
  const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);

  const names = { gemini: 'Gemini', groq: 'GPT-OSS 120B · Groq', llama: 'Llama 3.3 70B · Cloudflare' };
  const models = Object.fromEntries(Object.keys(names).map(id => [id, { status: 'PENDING' }]));
  const session = { session_id: 'test-session', models, problem: { prompt: 'Timetable' } };
  const cooldown = { groq: 60 };
  const extractions = [];
  let runtimeReads = 0;
  let geminiRequests = 0;
  await page.route(origin + '/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/runtime') {
      runtimeReads++;
      return route.fulfill({ json: { mode: 'live', models: Object.entries(names).map(([id, label]) => ({
        model_id: id, provider: id === 'llama' ? 'cloudflare' : id, label, quota: { cooldown_seconds: cooldown[id] || 0 },
      })) } });
    }
    if (path === '/api/sessions') return route.fulfill({ json: session });
    if (path.endsWith('/extract')) {
      const ids = route.request().postDataJSON().model_ids;
      extractions.push(ids);
      for (const id of ids) {
        if (id === 'gemini') {
          geminiRequests++;
          if (geminiRequests === 1) models[id] = { status: 'FAILED', failure: { code: 'model_overloaded', retryable: true } };
          if (geminiRequests === 2) {
            models[id] = { status: 'FAILED', failure: { code: 'unexpected_error' }, proposal: { proposal_id: 'p' } };
            cooldown.gemini = 60;
          }
          if (geminiRequests === 3) models[id] = { status: 'DRAFT', draft: { data: {} }, proposal: { proposal_id: 'p' } };
        } else if (id === 'llama') {
          models[id] = { status: 'DRAFT', draft: { data: {} }, proposal: { proposal_id: 'g' } };
          cooldown.groq = 0;
        } else {
          models[id] = { status: 'FAILED', failure: { code: 'request_budget_exceeded', retryable: false } };
        }
      }
      return route.fulfill({ json: session });
    }
    if (path.endsWith('/confirm')) {
      models.gemini = { ...models.gemini, status: 'CONFIRMED', snapshot: { snapshot_id: 's', data: {} } };
      return route.fulfill({ json: session });
    }
    throw new Error('Unexpected API request: ' + path);
  });

  await page.goto(origin + '/#requirements');
  await page.getByRole('textbox', { name: 'Describe your timetable' }).fill('Timetable');
  const create = page.getByRole('button', { name: 'Create session', exact: true });
  await create.waitFor();
  await page.waitForFunction(() => !document.querySelector('.wf-composer button')?.disabled);
  const initialReads = runtimeReads;
  await create.click();
  const select = page.getByLabel('Selected model', { exact: true });
  await select.waitFor();
  assert.deepEqual(await select.locator('option').allTextContents(), Object.values(names));
  assert.equal(runtimeReads, initialReads);

  const extract = page.getByRole('button', { name: 'Extract requirements', exact: true });
  await select.selectOption('groq');
  assert.equal(await extract.isDisabled(), true);
  await select.selectOption('gemini');
  await extract.click();
  await page.locator('.studio-toast.is-error').getByText(/Gemini:.*high demand/).waitFor();
  await page.getByRole('button', { name: 'Extract pending models (1)' }).click();
  assert.deepEqual(extractions, [['gemini'], ['llama']]);

  await select.selectOption('groq');
  await extract.click();
  await page.locator('.studio-toast.is-error').getByText(/GPT-OSS 120B.*token budget/).waitFor();
  assert.equal(await page.getByRole('button', { name: /Extract (pending|for all) models/ }).count(), 0);
  await select.selectOption('gemini');
  await page.getByRole('button', { name: 'Retry extraction' }).click();
  const resume = page.getByRole('button', { name: 'Resume extraction' });
  await resume.waitFor();
  await page.getByText(/This model is on cooldown/).waitFor();
  const readsBeforeResume = runtimeReads;
  await resume.click();
  await page.getByRole('button', { name: 'Confirm requirements' }).click();
  await page.getByRole('button', { name: 'Generate timetable' }).waitFor();
  assert.equal(runtimeReads, readsBeforeResume);
  assert.deepEqual(extractions, [['gemini'], ['llama'], ['groq'], ['gemini'], ['gemini']]);
});
