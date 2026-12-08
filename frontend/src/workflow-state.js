export function runtimePrompt(runtime) {
  return runtime?.mode === 'mock' && typeof runtime.demo_prompt === 'string' ? runtime.demo_prompt : '';
}

export function modelCatalog(runtime, session) {
  const mockLabels = {
    'gemini-mock': 'Gemini',
    'groq-llama-mock': 'Groq',
    'llama-mock': 'Llama 3.3 70B · Cloudflare',
    'openai-mock': 'OpenAI',
    'qwen-mock': 'Qwen',
    'gemma-mock': 'Gemma 4 26B A4B · Google',
  };
  function displayName(id, label) {
    if (label && label !== id) return label;
    return runtime?.mode === 'mock' && Object.hasOwn(mockLabels, id) ? mockLabels[id] : id;
  }
  const models = new Map((runtime?.models || []).map((model) => [model.model_id, { ...model, label: displayName(model.model_id, model.label) }]));
  for (const modelId of Object.keys(session?.models || {})) {
    if (!models.has(modelId)) models.set(modelId, { model_id: modelId, label: displayName(modelId) });
  }
  return [...models.values()];
}

export const editorKey = (sessionId, modelId) => JSON.stringify([sessionId, modelId]);

export function reconcileEditors(editors, session, resetModelIds = []) {
  const next = { ...editors };
  for (const [modelId, workspace] of Object.entries(session.models || {})) {
    const key = editorKey(session.session_id, modelId);
    const source = workspace?.draft?.data ? JSON.stringify(workspace.draft.data, null, 2) : '';
    const previous = editors[key];
    const preserveEdits = previous && previous.text !== previous.source && !resetModelIds.includes(modelId);
    next[key] = { source, text: preserveEdits ? previous.text : source };
  }
  return next;
}

export function reconcileFailureTimes(previous, session, receivedAt) {
  const next = { ...previous };
  for (const [modelId, workspace] of Object.entries(session.models || {})) {
    const key = editorKey(session.session_id, modelId);
    if (!workspace.failure) { delete next[key]; continue; }
    const marker = JSON.stringify([workspace.attempts?.at(-1)?.attempt_id, workspace.failure]);
    if (next[key]?.marker !== marker) next[key] = { marker, receivedAt };
  }
  return next;
}

export function comparisonRows(catalog, session, comparison) {
  const report = new Map((comparison?.report?.rows || []).map((row) => [row.model_id, row]));
  const summary = new Map((comparison?.models || []).map((row) => [row.model_id, row]));
  return catalog.map((model) => ({
    ...summary.get(model.model_id),
    ...report.get(model.model_id),
    model_id: model.model_id,
    label: model.label,
    status: session?.models?.[model.model_id]?.status || 'PENDING',
    failure: session?.models?.[model.model_id]?.failure,
  }));
}

const failureMessages = {
  timeout: 'The model timed out.',
  network_error: 'The connection to the provider was interrupted.',
  rate_limit: 'The provider’s request limit was reached.',
  local_rate_limit: 'This model has reached its request budget.',
  admission_unavailable: 'Quota information is temporarily unavailable.',
  provider_unavailable: 'The provider is temporarily unavailable. Try again later.',
  model_overloaded: 'This model is experiencing high demand. Try another model or retry later.',
  coordinator_busy: 'Other requests are in progress.',
  configuration_error: 'Check the provider configuration.',
  auth_error: 'The provider rejected the credentials.',
  permission_denied: 'This account cannot access the selected model.',
  model_unavailable: 'The configured model is unavailable.',
  quota_exceeded: 'The provider account has reached its quota. Check the account’s usage limits.',
  credit_balance_exhausted: 'The provider account has no prepaid credits. Add credits to resume.',
  spend_limit_exceeded: 'The provider account has reached its spending limit. Check the project’s billing limits.',
  request_budget_exceeded: 'The request exceeds the token budget.',
  invalid_json: 'The model returned invalid JSON.',
  invalid_schema: 'The model’s response does not match the timetable format.',
  invalid_envelope: 'The provider returned an unexpected response format.',
  incomplete_response: 'The model returned an incomplete response.',
  output_truncated: 'The model’s response exceeded the length limit.',
  provider_refusal: 'The provider declined the request.',
  provider_error: 'The provider reported an error.',
  http_error: 'The provider rejected the request.',
  unsupported_encoding: 'This response encoding is unsupported.',
  response_too_large: 'The response exceeded the size limit.',
  input_too_large: 'The input exceeded the size limit.',
  resource_limit: 'The timetable exceeds the processing limits.',
  model_mismatch: 'The response belongs to a different model or version.',
  invalid_request: 'The model received invalid input.',
  invalid_response: 'The model returned an unexpected result for this operation.',
  unexpected_error: 'The operation could not be completed.',
};
export function failureMessage(failure) {
  return Object.hasOwn(failureMessages, failure?.code) ? failureMessages[failure.code] : failureMessages.unexpected_error;
}

export function remainingCooldown(workspace, { receivedAt = 0, now = Date.now(), cooldownSeconds = 0, cooldownReceivedAt = 0 } = {}) {
  const waitUntil = (seconds, start) => Number.isFinite(seconds) && seconds > 0 ? start + seconds * 1000 : 0;
  const expires = Math.max(waitUntil(workspace?.failure?.retry_after_seconds, receivedAt), waitUntil(cooldownSeconds, cooldownReceivedAt));
  return Math.max(0, Math.ceil((expires - now) / 1000));
}

export function extractionAction(workspace) {
  if (!workspace || workspace.snapshot) return null;
  if (workspace.status === 'PENDING' && !workspace.failure && !workspace.proposal && !workspace.draft
      && !workspace.attempts?.length && !workspace.history_counts?.attempts) return 'extract';
  if (workspace.status !== 'FAILED') return null;
  if (workspace.proposal && (!workspace.draft || workspace.attempts?.at(-1)?.operation === 'extract')) return 'resume';
  return !workspace.proposal && !workspace.draft ? 'retry' : null;
}

export function solveRetryState(workspace, timing) {
  const reusesResult = workspace?.status === 'FAILED' && Boolean(workspace.snapshot?.snapshot_id)
    && workspace.solution?.snapshot_id === workspace.snapshot.snapshot_id;
  if (reusesResult) return { eligible: true, remainingSeconds: 0, reusesResult: true };
  const attempt = workspace?.attempts?.at(-1);
  const remainingSeconds = remainingCooldown(workspace, timing);
  const matchingAttempt = attempt?.operation !== 'solve' || attempt.snapshot_id === workspace?.snapshot?.snapshot_id;
  const canRetry = workspace?.failure?.retryable === true ||
    ['credit_balance_exhausted', 'spend_limit_exceeded', 'quota_exceeded'].includes(workspace?.failure?.code);
  const eligible = workspace?.status === 'FAILED' && Boolean(workspace.snapshot?.snapshot_id) && !workspace.solution
    && canRetry && matchingAttempt && remainingSeconds === 0;
  return { eligible, remainingSeconds, reusesResult: false };
}

export async function runSessionOperation(callback, { request, sessionId = null, affectedModels = [], isCurrent = () => true } = {}) {
  const outcome = { session: null, error: null, reconciliationError: null, stale: false };
  function validateSession(result) {
    if (!result?.session_id || !result.models || (sessionId && result.session_id !== sessionId)) {
      throw Object.assign(new Error('The server returned an incomplete session. Refresh the session to continue.'), { code: 'invalid_response' });
    }
    return result;
  }
  try {
    const result = await callback();
    if (!isCurrent()) return { ...outcome, stale: true };
    return { ...outcome, session: validateSession(result) };
  } catch (error) {
    outcome.error = error;
    if (!isCurrent()) return { ...outcome, stale: true };
    const uncertain = (error.status >= 500 && error.status <= 599) || error.status === 409
      || ['request_timeout', 'connection_error', 'invalid_response'].includes(error.code);
    if (!sessionId || affectedModels.length === 0 || !uncertain) return outcome;
    try {
      // Reconcile state once; never repeat a mutation whose result may already exist.
      const result = await request(`/sessions/${encodeURIComponent(sessionId)}`);
      if (!isCurrent()) return { ...outcome, stale: true };
      return { ...outcome, session: validateSession(result) };
    } catch (reconciliationError) {
      return { ...outcome, reconciliationError, stale: !isCurrent() };
    }
  }
}

export async function runExclusive(lock, callback) {
  if (lock.current) return;
  lock.current = true;
  try { return await callback(); }
  finally { lock.current = false; }
}

export function createLatestRequest() {
  let active = null;
  return {
    begin() {
      active?.abort();
      const controller = new AbortController();
      active = controller;
      return { signal: controller.signal, isCurrent: () => active === controller && !controller.signal.aborted };
    },
    cancel() { active?.abort(); active = null; },
  };
}
