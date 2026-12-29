import type { QueryClient } from '@tanstack/react-query';
import { ApiError, apiData } from '../../lib/api';
import { getAuth, incrementalUpdates } from '../../lib/auth';
import { mergeEntries, storedEntry, type ChatEntry, type ChatRecord } from './chat-state';

const pageSize = 50;
const recoveryLimit = 200;
export const chatHistoryKey = ['chat', 'history'] as const;

export interface ChatHistory {
  entries: ChatEntry[];
  cursor: number;
  mixedRevision: number;
  before?: { before_id?: string; before_inbox_id?: string };
  hasOlder: boolean;
  readingOlder: boolean;
}

export function chatHistoryDenied(error: unknown): error is ApiError {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

export function readHistory(signal: AbortSignal, window: Record<string, string> = {}) {
  const params = new URLSearchParams({ limit: String(pageSize), include_inbox: 'true', ...window });
  return apiData<ChatRecord[]>(`/api/history?${params}`, { signal });
}

export async function latestHistory(signal: AbortSignal, mixedRevision = 0): Promise<ChatHistory> {
  const records = await readHistory(signal);
  return { entries: records.map(storedEntry), cursor: Math.max(0, ...records.map(record => record.id)), mixedRevision,
    hasOlder: records.length === pageSize, readingOlder: false };
}

export async function recoverHistory(current: ChatHistory, signal: AbortSignal, mixedRevision = 0): Promise<ChatHistory> {
  if (current.readingOlder) return current;
  // A timeline cursor cannot see Inbox arrivals. A page of only QQ originals has no timeline boundary.
  if (!incrementalUpdates() || current.mixedRevision !== mixedRevision || !current.cursor) {
    return latestHistory(signal, mixedRevision);
  }
  const records = await readHistory(signal, { since_id: String(current.cursor), limit: String(recoveryLimit + 1) });
  if (records.length > recoveryLimit) return latestHistory(signal, mixedRevision);
  if (!records.length) return current;
  const entries = mergeEntries(current.entries, records.map(storedEntry));
  return { ...current, entries, cursor: records.at(-1)!.id,
    hasOlder: current.hasOlder || entries.length < current.entries.length + records.length };
}

export async function olderHistory(current: ChatHistory, signal: AbortSignal): Promise<ChatHistory> {
  if (!current.hasOlder) return current;
  // Keep both bounds when an older page displaces the last visible row from one store.
  const before = { ...current.before };
  const timeline = current.entries.find(entry => entry.id !== undefined && entry.id > 0)?.id;
  const inbox = current.entries.find(entry => entry.id !== undefined && entry.id < 0)?.id;
  if (timeline) before.before_id = String(timeline);
  if (inbox) before.before_inbox_id = String(-inbox);
  const records = await readHistory(signal, before);
  return { ...current, before, entries: mergeEntries(current.entries, records.map(storedEntry), 'older'),
    hasOlder: records.length === pageSize, readingOlder: current.readingOlder || records.length > 0 };
}

export async function readChatPage(
  client: QueryClient, target: 'older' | 'latest', signal: AbortSignal, beforeWrite?: () => void, mixedRevision = 0,
) {
  const filter = { queryKey: chatHistoryKey, exact: true };
  const owner = client.getQueryCache().find<ChatHistory>(filter);
  const session = getAuth();
  const initial = owner?.state.data;
  if (session.mode !== 'ready' || !owner || !initial || chatHistoryDenied(owner.state.error)) return;

  const errorCount = owner.state.errorUpdateCount;
  const ownsSession = () => !signal.aborted && getAuth() === session && client.getQueryCache().find(filter) === owner;
  const canWrite = () => ownsSession() && owner.state.data === initial
    && owner.state.errorUpdateCount === errorCount && !chatHistoryDenied(owner.state.error);
  try {
    await client.cancelQueries(filter);
    if (!canWrite()) return;
    const next = target === 'older' ? await olderHistory(initial, signal) : await latestHistory(signal, mixedRevision);
    if (!canWrite()) return;
    beforeWrite?.();
    client.setQueryData(chatHistoryKey, next);
  } catch (error) {
    if (!ownsSession()) return;
    if (chatHistoryDenied(error)) {
      await client.cancelQueries(filter);
      if (ownsSession()) owner.setState({ data: undefined, dataUpdatedAt: 0, error, status: 'error',
        errorUpdateCount: owner.state.errorUpdateCount + 1 });
    } else if (canWrite()) {
      throw error;
    }
  }
}
