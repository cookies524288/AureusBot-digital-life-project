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
  hasOlder: boolean;
  readingOlder: boolean;
}

export function chatHistoryDenied(error: unknown): error is ApiError {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

export function readHistory(signal: AbortSignal, window: Record<string, string> = {}) {
  const params = new URLSearchParams({ limit: String(pageSize), ...window });
  return apiData<ChatRecord[]>(`/api/history?${params}`, { signal });
}

export async function latestHistory(signal: AbortSignal): Promise<ChatHistory> {
  const records = await readHistory(signal);
  return { entries: records.map(storedEntry), cursor: records.at(-1)?.id ?? 0,
    hasOlder: records.length === pageSize, readingOlder: false };
}

export async function recoverHistory(current: ChatHistory, signal: AbortSignal): Promise<ChatHistory> {
  if (current.readingOlder) return current;
  if (!incrementalUpdates()) return latestHistory(signal);
  // 重连/增量补拉包含用户消息与回复，避免仅拉回复导致用户消息长期缺失。
  const records = await readHistory(signal, { since_id: String(current.cursor), limit: String(recoveryLimit + 1) });
  if (records.length > recoveryLimit) return latestHistory(signal);
  if (!records.length) return current;
  const entries = mergeEntries(current.entries, records.map(storedEntry));
  return { ...current, entries, cursor: records.at(-1)!.id,
    hasOlder: current.hasOlder || entries.length < current.entries.length + records.length };
}

export async function olderHistory(current: ChatHistory, signal: AbortSignal): Promise<ChatHistory> {
  const before = current.entries[0]?.id;
  if (!current.hasOlder || before === undefined) return current;
  const records = await readHistory(signal, { before_id: String(before) });
  return { ...current, entries: mergeEntries(current.entries, records.map(storedEntry), 'older'),
    hasOlder: records.length === pageSize, readingOlder: current.readingOlder || records.length > 0 };
}

export async function readChatPage(
  client: QueryClient, target: 'older' | 'latest', signal: AbortSignal, beforeWrite?: () => void,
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
    const next = target === 'older' ? await olderHistory(initial, signal) : await latestHistory(signal);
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
