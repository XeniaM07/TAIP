import { useEffect, useMemo, useRef, useState } from 'react';
import { createApiClient } from './api.js';
import { editorKey, extractionAction, failureMessage, remainingCooldown, modelCatalog, reconcileEditors, reconcileFailureTimes, runExclusive, runSessionOperation, runtimePrompt, solveRetryState } from './workflow-state.js';

export const request = createApiClient({ baseUrl: import.meta.env.VITE_API_URL || '/api' });
const segment = encodeURIComponent;
const completedMessages = {
  create: 'Session created.',
  extract: 'Requirements extracted.',
  save: 'Changes saved.',
  confirm: 'Requirements confirmed.',
  solve: 'Timetable ready.',
  verify: 'Verification complete.',
  refresh: 'Session refreshed.',
};

export function useWorkflow({ fresh }) {
  const workspaceController = useRef(null);
  const [runtime, setRuntime] = useState(null);
  const [runtimeFailed, setRuntimeFailed] = useState(false);
  const [runtimeReceivedAt, setRuntimeReceivedAt] = useState(0);
  const [runtimeWarning, setRuntimeWarning] = useState('');
  const [prompt, setPrompt] = useState('');
  const canPrefillPrompt = useRef(!fresh);
  const [session, setSession] = useState(null);
  const activeSessionId = useRef(null);
  const [failureTimes, setFailureTimes] = useState({});
  const [selectedModel, setSelectedModel] = useState('');
  const [editors, setEditors] = useState({});
  const [pending, setPending] = useState(null);
  const busy = pending !== null;
  const busyRef = useRef(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(fresh ? 'Ready for a new timetable.' : '');
  const [now, setNow] = useState(Date.now());
  const catalog = useMemo(() => modelCatalog(runtime, session), [runtime, session]);
  const selected = catalog.find((model) => model.model_id === selectedModel);
  const workspace = session?.models?.[selectedModel];
  const currentEditorKey = editorKey(session?.session_id, selectedModel);
  const editor = editors[currentEditorKey];
  const draftText = editor?.text || '';
  const dirty = Boolean(editor && editor.text !== editor.source);
  function timingFor(model) {
    return {
      receivedAt: failureTimes[editorKey(session?.session_id, model?.model_id)]?.receivedAt,
      now, cooldownSeconds: model?.quota?.cooldown_seconds, cooldownReceivedAt: runtimeReceivedAt,
    };
  }
  const quotaRemaining = remainingCooldown(workspace, timingFor(selected));
  const retry = solveRetryState(workspace, timingFor(selected));
  const selectedExtraction = extractionAction(workspace);
  const bulkExtractionIds = catalog.filter((model) => {
    const candidate = session?.models?.[model.model_id];
    return extractionAction(candidate) === 'extract' && !remainingCooldown(candidate, timingFor(model));
  }).map((model) => model.model_id);
  const lastAttempt = workspace?.attempts?.at(-1);

  function acceptRuntime(result) {
    setRuntime(result);
    setRuntimeFailed(false);
    const receivedAt = Date.now();
    setRuntimeReceivedAt(receivedAt);
    setNow(receivedAt);
    setRuntimeWarning('');
    setSelectedModel((current) => current || result.models?.[0]?.model_id || '');
  }

  useEffect(() => {
    const controller = new AbortController();
    workspaceController.current = controller;
    request('/runtime', { signal: controller.signal }).then((result) => {
      acceptRuntime(result);
      if (canPrefillPrompt.current) setPrompt(runtimePrompt(result));
    }).catch((err) => {
      if (err.name !== 'AbortError') {
        setRuntimeFailed(true);
        setError(err.message);
      }
    });
    return () => controller.abort();
  }, []);

  function workspaceRequest(path, options) {
    return request(path, { ...options, signal: workspaceController.current.signal });
  }

  useEffect(() => {
    const failureWaiting = Object.entries(session?.models || {}).some(([id, model]) => (failureTimes[editorKey(session.session_id, id)]?.receivedAt || 0) + (model.failure?.retry_after_seconds || 0) * 1000 > now);
    const quotaWaiting = (runtime?.models || []).some((model) => runtimeReceivedAt + (model.quota?.cooldown_seconds || 0) * 1000 > now);
    if (!failureWaiting && !quotaWaiting) return;
    const timer = setTimeout(() => setNow(Date.now()), 1000);
    return () => clearTimeout(timer);
  }, [session, failureTimes, runtime, runtimeReceivedAt, now]);

  async function refreshRuntime() {
    try {
      acceptRuntime(await workspaceRequest('/runtime'));
    } catch (err) {
      if (err.name !== 'AbortError') setRuntimeWarning('Model usage could not be refreshed.');
    }
  }

  function acceptSession(result, resetModels = []) {
    const receivedAt = Date.now();
    const changed = activeSessionId.current !== result.session_id;
    activeSessionId.current = result.session_id;
    setSession(result);
    setFailureTimes((current) => reconcileFailureTimes(changed ? {} : current, result, receivedAt));
    setNow(receivedAt);
    setEditors((current) => reconcileEditors(changed ? {} : current, result, resetModels));
    setSelectedModel((current) => result.models[current] ? current : Object.keys(result.models)[0] || '');
  }

  async function action(operation, callback, affectedModels = [], resetModels = []) {
    return runExclusive(busyRef, async () => {
      const refreshUsage = operation === 'refresh' || (operation === 'solve' && !retry.reusesResult)
        || (operation === 'extract' && affectedModels.some(id => !session?.models[id]?.proposal));
      setPending({ operation, modelIds: affectedModels });
      setError(''); setNotice('');
      try {
        const currentSessionId = activeSessionId.current;
        const outcome = await runSessionOperation(callback, {
          request: workspaceRequest, sessionId: affectedModels.length > 0 ? currentSessionId : null, affectedModels,
          isCurrent: () => !workspaceController.current.signal.aborted && activeSessionId.current === currentSessionId,
        });
        if (outcome.stale) return;
        const failed = affectedModels.filter(id => outcome.session?.models[id]?.status === 'FAILED');
        if (outcome.session) {
          acceptSession(outcome.session, outcome.error ? [] : resetModels.filter(id => !failed.includes(id)));
          if (!outcome.error && failed.length) {
            setError(failed.map(id => {
              const model = catalog.find(item => item.model_id === id);
              return (model?.label || id) + ': ' + failureMessage(outcome.session.models[id].failure);
            }).join(' '));
          } else if (!outcome.error) {
            setNotice(completedMessages[operation]);
          }
        }
        if (refreshUsage) await refreshRuntime();
        if (outcome.error) {
          const err = outcome.error;
          const recoveryHint = outcome.session ? ' The session has been refreshed.'
            : outcome.reconciliationError?.status === 409 || err.status === 409 ? ' The operation may still be running. Refresh the session after it finishes.'
              : affectedModels.length > 0 ? ' Refresh the session before retrying.' : '';
          setError(`${err.message}${err.retryAfterSeconds != null ? ` Try again in ${err.retryAfterSeconds} s.` : ''}${recoveryHint}`);
        }
        return Boolean(outcome.session && !outcome.error && !failed.length);
      } catch (err) {
        setError(`${err.message}${err.retryAfterSeconds != null ? ` Try again in ${err.retryAfterSeconds} s.` : ''}`);
      } finally { setPending(null); }
    });
  }

  async function reloadCatalog() {
    return runExclusive(busyRef, async () => {
      setPending({ operation: 'reload' }); setError(''); setRuntimeFailed(false);
      try {
        const result = await workspaceRequest('/runtime');
        acceptRuntime(result);
        if (canPrefillPrompt.current) setPrompt(runtimePrompt(result));
      } catch (err) {
        if (err.name !== 'AbortError') {
          setRuntimeFailed(true);
          setError(err.message);
        }
      } finally { setPending(null); }
    });
  }

  function createSession() {
    return workspaceRequest('/sessions', { method: 'POST', body: JSON.stringify({ prompt }) });
  }

  function extract(modelIds) {
    return workspaceRequest(`/sessions/${segment(session.session_id)}/extract`, { method: 'POST', body: JSON.stringify({ model_ids: modelIds }) });
  }

  function saveDraft() {
    let data;
    try { data = JSON.parse(draftText); } catch { throw new Error('The draft contains invalid JSON.'); }
    return workspaceRequest(`/sessions/${segment(session.session_id)}/drafts/${segment(selectedModel)}?session_view=true`, { method: 'PATCH', body: JSON.stringify({ data }) });
  }

  function modelAction(actionName) {
    return workspaceRequest(`/sessions/${segment(session.session_id)}/models/${segment(selectedModel)}/${actionName}?session_view=true`, { method: 'POST' });
  }

  function changePrompt(value) {
    canPrefillPrompt.current = false;
    setPrompt(value);
  }

  function changeDraft(value) {
    setEditors(current => ({...current, [currentEditorKey]: {...current[currentEditorKey], text: value}}));
  }

  return {
    runtime, runtimeFailed, session, catalog, workspace, selectedModel, prompt, draftText, dirty, busy,
    extractingModels: pending?.operation === 'extract' ? pending.modelIds : null,
    retry, quotaRemaining, selectedExtraction, bulkExtractionIds, lastAttempt, runtimeWarning, error, notice,
    clearMessage: () => { setNotice(''); setError(''); },
    onSelectModel: setSelectedModel, onPromptChange: changePrompt, onDraftChange: changeDraft,
    onReload: reloadCatalog,
    onCreate: () => action('create', createSession),
    onExtract: () => {
      if (!selectedExtraction || (selectedExtraction !== 'resume' && (quotaRemaining > 0 || dirty))) return;
      const ids = [selectedModel];
      return action('extract', () => extract(ids), ids, selectedExtraction === 'resume' ? [] : ids);
    },
    onExtractPending: () => {
      if (bulkExtractionIds.length) return action('extract', () => extract(bulkExtractionIds), bulkExtractionIds, bulkExtractionIds);
    },
    onSave: () => action('save', saveDraft, [selectedModel], [selectedModel]),
    onConfirm: () => action('confirm', () => modelAction('confirm'), [selectedModel]),
    onSolve: () => action('solve', () => modelAction('solve'), [selectedModel]),
    onVerify: () => action('verify', () => modelAction('verify'), [selectedModel]),
    onRefresh: () => action('refresh', () => workspaceRequest('/sessions/' + segment(session.session_id))),
  };
}
