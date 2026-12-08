import { useEffect, useMemo, useRef, useState } from 'react';
import { createApiClient } from './api.js';
import { editorKey, modelCatalog, reconcileEditors, reconcileFailureTimes, runExclusive, runSessionOperation, runtimePrompt, solveRetryState } from './workflow-state.js';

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
  const quotaRemaining = Math.max(0, Math.ceil((runtimeReceivedAt + (selected?.quota?.cooldown_seconds || 0) * 1000 - now) / 1000));
  const retry = solveRetryState(workspace, { receivedAt: failureTimes[currentEditorKey]?.receivedAt, now, cooldownSeconds: selected?.quota?.cooldown_seconds, cooldownReceivedAt: runtimeReceivedAt });
  const lastAttempt = workspace?.attempts?.at(-1);

  function acceptRuntime(result) {
    setRuntime(result);
    setRuntimeFailed(false);
    setRuntimeReceivedAt(Date.now());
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
      setPending({ operation, modelIds: affectedModels });
      setError(''); setNotice('');
      try {
        const currentSessionId = activeSessionId.current;
        const outcome = await runSessionOperation(callback, {
          request: workspaceRequest, sessionId: affectedModels.length > 0 ? currentSessionId : null, affectedModels,
          isCurrent: () => !workspaceController.current.signal.aborted && activeSessionId.current === currentSessionId,
        });
        if (outcome.stale) return;
        if (outcome.session) {
          acceptSession(outcome.session, outcome.error ? [] : resetModels);
          if (!outcome.error) {
            const failed = affectedModels.filter((id) => outcome.session.models[id]?.status === 'FAILED');
            setNotice(failed.length ? 'Some models reported errors. See Requirements for details.' : completedMessages[operation]);
          }
          await refreshRuntime();
        }
        if (outcome.error) {
          const err = outcome.error;
          const recoveryHint = outcome.session ? ' The session has been refreshed.'
            : outcome.reconciliationError?.status === 409 || err.status === 409 ? ' The operation may still be running. Refresh the session after it finishes.'
              : affectedModels.length > 0 ? ' Refresh the session before retrying.' : '';
          setError(`${err.message}${err.retryAfterSeconds != null ? ` Try again in ${err.retryAfterSeconds} s.` : ''}${recoveryHint}`);
        }
        return Boolean(outcome.session && !outcome.error);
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
    retry, quotaRemaining, lastAttempt, runtimeWarning, error, notice,
    clearMessage: () => { setNotice(''); setError(''); },
    onSelectModel: setSelectedModel, onPromptChange: changePrompt, onDraftChange: changeDraft,
    onReload: reloadCatalog,
    onCreate: () => action('create', createSession),
    onExtract: ids => action('extract', () => extract(ids), ids, ids),
    onSave: () => action('save', saveDraft, [selectedModel], [selectedModel]),
    onConfirm: () => action('confirm', () => modelAction('confirm'), [selectedModel]),
    onSolve: () => action('solve', () => modelAction('solve'), [selectedModel]),
    onVerify: () => action('verify', () => modelAction('verify'), [selectedModel]),
    onRefresh: () => action('refresh', () => workspaceRequest('/sessions/' + segment(session.session_id))),
  };
}
