/** Detail jobs wait for loaded detail evidence, never a same-title feed card. */
import { noteId, type CreatorPost } from './creator.ts';
import { taskUrl, type CollectionTask, type TaskResult } from './protocol.ts';
export interface DetailPage {
  read(): CreatorPost[];
  currentUrl(): string;
  failure(): string | null;
  wait(ms: number): Promise<void>;
}
export async function executeDetailTask(task: CollectionTask, page: DetailPage): Promise<TaskResult> {
  const failed = (error: string): TaskResult => ({ task_id: task.id, status: 'failed', notes: [], error });
  try { taskUrl(task); } catch (error) { return failed(String(error)); }
  if (task.type !== 'detail') return failed('invalid_detail_task_type');
  // 12 × 750ms is a render-wait transport budget, below the 35s tab timeout.
  for (let attempt = 0; attempt < 12; attempt++) {
    const failure = page.failure();
    if (failure) return { task_id: task.id, status: failure === 'rate_limited' ? 'rate_limited' : 'failed', notes: [], error: failure };
    const visibleId = noteId(page.currentUrl());
    if (visibleId && visibleId !== task.note_id) return failed('detail_note_identity_mismatch');
    if (visibleId === task.note_id) {
      const details = page.read().filter(post => post.detail_read);
      const exact = details.find(post => post.note_id === task.note_id);
      if (exact) {
        if (exact.creator_id !== task.creator_id) return failed('detail_creator_identity_mismatch');
        return { task_id: task.id, status: 'ok', notes: [exact] };
      }
    }
    await page.wait(750);
  }
  return failed('detail_not_loaded');
}
