import { useEffect, useMemo, useRef, useState } from 'react';
import { createApiClient } from './api.js';
import { editorKey, modelCatalog, reconcileEditors, reconcileFailureTimes, runExclusive, runSessionOperation, runtimePrompt, solveRetryState } from './workflow-state.js';

export const request = createApiClient({ baseUrl: import.meta.env.VITE_API_URL || '/api' });
const segment = encodeURIComponent;

export function useWorkflow() {
  const [runtime, setRuntime] = useState(null);
  const [runtimeFailed, setRuntimeFailed] = useState(false);
  const [runtimeReceivedAt, setRuntimeReceivedAt] = useState(0);
  const [runtimeWarning, setRuntimeWarning] = useState('');
  const [prompt, setPrompt] = useState('');
  const promptEdited = useRef(false);
  const [session, setSession] = useState(null);
  const activeSessionId = useRef(null);
  const [failureTimes, setFailureTimes] = useState({});
  const [selectedModel, setSelectedModel] = useState('');
  const [editors, setEditors] = useState({});
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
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
    request('/runtime', { signal: controller.signal }).then((result) => {
      acceptRuntime(result);
      if (!promptEdited.current) setPrompt(runtimePrompt(result));
    }).catch((err) => {
      if (err.name !== 'AbortError') {
        setRuntimeFailed(true);
        setError(err.message);
      }
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const failureWaiting = Object.entries(session?.models || {}).some(([id, model]) => (failureTimes[editorKey(session.session_id, id)]?.receivedAt || 0) + (model.failure?.retry_after_seconds || 0) * 1000 > now);
    const quotaWaiting = (runtime?.models || []).some((model) => runtimeReceivedAt + (model.quota?.cooldown_seconds || 0) * 1000 > now);
    if (!failureWaiting && !quotaWaiting) return;
    const timer = setTimeout(() => setNow(Date.now()), 1000);
    return () => clearTimeout(timer);
  }, [session, failureTimes, runtime, runtimeReceivedAt, now]);

  async function refreshRuntime() {
    try { acceptRuntime(await request('/runtime')); }
    catch { setRuntimeWarning('Datele despre consum nu au putut fi actualizate.'); }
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

  async function action(label, callback, affectedModels = [], resetModels = []) {
    return runExclusive(busyRef, async () => {
      setBusy(true); setError(''); setNotice('');
      try {
        const currentSessionId = activeSessionId.current;
        const outcome = await runSessionOperation(callback, {
          request, sessionId: affectedModels.length > 0 ? currentSessionId : null, affectedModels,
          isCurrent: () => activeSessionId.current === currentSessionId,
        });
        if (outcome.stale) return;
        if (outcome.session) {
          acceptSession(outcome.session, outcome.error ? [] : resetModels);
          if (!outcome.error) {
            const failed = affectedModels.filter((id) => outcome.session.models[id]?.status === 'FAILED');
            setNotice(failed.length ? 'Unele modele au întâmpinat erori. Detaliile sunt în secțiunea Cerințe.' : label);
          }
          await refreshRuntime();
        }
        if (outcome.error) {
          const err = outcome.error;
          const recoveryHint = outcome.session ? ' Starea sesiunii a fost actualizată.'
            : outcome.reconciliationError?.status === 409 || err.status === 409 ? ' Operația poate fi încă în curs. Actualizează sesiunea după finalizare.'
              : affectedModels.length > 0 ? ' Actualizează sesiunea înainte de a reîncerca.' : '';
          setError(`${err.message}${err.retryAfterSeconds != null ? ` Reîncearcă peste ${err.retryAfterSeconds} s.` : ''}${recoveryHint}`);
        }
        return Boolean(outcome.session && !outcome.error);
      } catch (err) {
        setError(`${err.message}${err.retryAfterSeconds != null ? ` Reîncearcă peste ${err.retryAfterSeconds} s.` : ''}`);
      } finally { setBusy(false); }
    });
  }

  async function reloadCatalog() {
    return runExclusive(busyRef, async () => {
      setBusy(true); setError(''); setRuntimeFailed(false);
      try {
        const result = await request('/runtime');
        acceptRuntime(result);
        if (!promptEdited.current) setPrompt(runtimePrompt(result));
      } catch (err) { setRuntimeFailed(true); setError(err.message); }
      finally { setBusy(false); }
    });
  }

  function createSession() {
    return request('/sessions', { method: 'POST', body: JSON.stringify({ prompt }) });
  }

  function extract(modelIds) {
    return request(`/sessions/${segment(session.session_id)}/extract`, { method: 'POST', body: JSON.stringify({ model_ids: modelIds }) });
  }

  function saveDraft() {
    let data;
    try { data = JSON.parse(draftText); } catch { throw new Error('Datele JSON nu sunt valide.'); }
    return request(`/sessions/${segment(session.session_id)}/drafts/${segment(selectedModel)}?session_view=true`, { method: 'PATCH', body: JSON.stringify({ data }) });
  }

  function modelAction(actionName) {
    return request(`/sessions/${segment(session.session_id)}/models/${segment(selectedModel)}/${actionName}?session_view=true`, { method: 'POST' });
  }

  function changePrompt(value) {
    promptEdited.current = true;
    setPrompt(value);
  }

  function prepareNew() {
    promptEdited.current = false;
    setPrompt(runtimePrompt(runtime));
    setNotice('');
    setError('');
  }

  function changeDraft(value) {
    setEditors(current => ({...current, [currentEditorKey]: {...current[currentEditorKey], text: value}}));
  }

  return {
    runtime, runtimeFailed, session, catalog, workspace, selectedModel, prompt, draftText, dirty, busy,
    retry, quotaRemaining, lastAttempt, runtimeWarning, error, notice, prepareNew,
    clearMessage: () => { setNotice(''); setError(''); },
    onSelectModel: setSelectedModel, onPromptChange: changePrompt, onDraftChange: changeDraft,
    onReload: reloadCatalog,
    onCreate: () => action('Sesiunea a fost creată.', createSession),
    onExtract: ids => action('Cerințele au fost extrase.', () => extract(ids), ids, ids),
    onSave: () => action('Modificările au fost salvate.', saveDraft, [selectedModel], [selectedModel]),
    onConfirm: () => action('Cerințele au fost confirmate.', () => modelAction('confirm'), [selectedModel]),
    onSolve: () => action('Orarul este pregătit.', () => modelAction('solve'), [selectedModel]),
    onVerify: () => action('Verificarea s-a încheiat.', () => modelAction('verify'), [selectedModel]),
    onRefresh: () => action('Sesiunea a fost actualizată.', () => request('/sessions/' + segment(session.session_id))),
  };
}
