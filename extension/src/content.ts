import { collectCreatorObservation, installCreatorCollector, noteId, absoluteTime, type CreatorPost } from './creator.ts';
import { readSearchNotes } from './page-state.ts';
import { executeDetailTask } from './detail-task.ts';
import { classifyPageFailure, type CollectionTask, type TaskResult } from './protocol.ts';

installCreatorCollector(window, document);
const delay = (ms: number): Promise<void> => new Promise(resolve => window.setTimeout(resolve, ms));
function pageFailure(): string | null {
  // Only dialog/login/risk regions are inspected; a post discussing login is not a login gate.
  const dialogs = document.querySelectorAll('.login-container, .login-modal, .captcha-container, .risk-control, [role="dialog"]');
  return classifyPageFailure(Array.from(dialogs)
    .filter(item => item.getClientRects().length > 0 && item.getAttribute('aria-hidden') !== 'true')
    .map(item => item.textContent || '').join(' '));
}
function readPosts(): CreatorPost[] {
  const direct = collectCreatorObservation(document, location.href).posts;
  const merged = new Map(direct.map(post => [post.note_id, post]));
  for (const value of readSearchNotes()) {
    const note = value as Record<string, unknown>;
    const id = noteId(String(note.url || ''));
    if (!id || !note.creator_id || !note.title || merged.has(id)) continue;
    merged.set(id, {
      note_id: id, creator_id: String(note.creator_id), creator_name: String(note.creator_name || note.author || ''),
      title: String(note.title), body: '', url: String(note.url), detail_read: false, published_at: absoluteTime(note.published_at),
      like_count: typeof note.like_count === 'number' ? note.like_count : undefined,
      comment_count: typeof note.comment_count === 'number' ? note.comment_count : undefined,
      collect_count: typeof note.collect_count === 'number' ? note.collect_count : undefined,
    });
  }
  return [...merged.values()].slice(0, 100);
}
export async function executeTask(task: CollectionTask): Promise<TaskResult> {
  if (task.type === 'detail') {
    return executeDetailTask(task, {
      read: readPosts, currentUrl: () => location.href, failure: pageFailure, wait: delay,
    });
  }
  const notes = new Map<string, CreatorPost>();
  // Initial render wait is bounded; task timeout in background bounds the entire tab.
  for (let attempt = 0; attempt < 12; attempt++) {
    const failure = pageFailure();
    if (failure) return { task_id: task.id, status: failure === 'rate_limited' ? 'rate_limited' : 'failed', notes: [], error: failure };
    for (const note of readPosts()) notes.set(note.note_id, note);
    if (notes.size) break;
    await delay(750);
  }
  // Only explicit collection tasks scroll. Passive browsing is never moved.
  for (let round = 0; task.type === 'creator' && notes.size && round < 3 && notes.size < 100; round++) {
    const previous = notes.size;
    const scroller = document.querySelector<HTMLElement>('.feeds-container, .note-list') || document.scrollingElement;
    scroller?.scrollBy({ top: window.innerHeight, behavior: 'instant' });
    await delay(1000);
    const failure = pageFailure();
    if (failure) return { task_id: task.id, status: failure === 'rate_limited' ? 'rate_limited' : 'failed', notes: [...notes.values()], error: failure };
    for (const note of readPosts()) notes.set(note.note_id, note);
    if (notes.size === previous) break;
  }
  return { task_id: task.id, status: notes.size ? 'ok' : 'empty', notes: [...notes.values()].slice(0, 100), ...(notes.size ? {} : { error: 'no_public_author_identified_notes' }) };
}
let running = false;
chrome.runtime.onMessage.addListener((message, _sender, respond) => {
  if (message?.type !== 'EXECUTE_TASK') return;
  if (running) { respond({ error: 'task_already_running' }); return; }
  running = true;
  void executeTask(message.task as CollectionTask).then(respond).catch((error: unknown) => {
    respond({ task_id: message.task.id, status: 'failed', notes: [], error: String(error) });
  }).finally(() => { running = false; });
  return true;
});
