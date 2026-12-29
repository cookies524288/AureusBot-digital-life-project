import type { ChatFrame, ChatSend } from '../../lib/ws';

export interface ChatRecord {
  id: number;
  time: string;
  who: string;
  channel: string;
  content: string;
  sender?: string;
  message_key?: string;
  delivery_key?: string;
}

export type ChatEntry = Omit<ChatRecord, 'id'> & {
  key: string;
  id?: number;
  notice?: boolean;
};

type PendingSend = ChatSend & { draftRevision: number };
type SendFailure = { reason: string; text: string; uncertain: boolean };

export type ChatSnapshot = {
  connected: boolean;
  draft: string;
  entries: ChatEntry[];
  pending: PendingSend | null;
  failure: SendFailure | null;
  typing: boolean | null;
  typingRevision: number;
  revision: number;
  mixedRevision: number;
};

export const historyWindowLimit = 500;
const PENDING_TIMEOUT_MS = 20_000;

export function storedEntry(record: ChatRecord): ChatEntry {
  return { ...record, key: record.delivery_key ?? record.message_key ?? `record:${record.id}` };
}

function compareEntries(left: ChatEntry, right: ChatEntry) {
  const elapsed = Date.parse(left.time) - Date.parse(right.time);
  if (elapsed || left.id === undefined || right.id === undefined) return elapsed;
  // Date.parse truncates the last three digits of stored microsecond timestamps.
  const remainder = (time: string) => Number(/\.\d{3}(\d{3})/.exec(time)?.[1] ?? 0);
  const difference = remainder(left.time) - remainder(right.time);
  if (difference) return difference;
  if (left.id < 0 && right.id < 0) return right.id - left.id;
  if (left.id < 0 || right.id < 0) return left.id < 0 ? 1 : -1;
  return left.id - right.id;
}

export function mergeEntries(current: ChatEntry[], incoming: ChatEntry[], keep: 'older' | 'latest' = 'latest') {
  const entries = new Map(current.map(entry => [entry.key, entry]));
  for (const entry of incoming) {
    // 服务端记录可能以 delivery_key 为主键；若与本地 accepted 的 message_key 重复则移除旧临时项。
    if (entry.message_key && entry.message_key !== entry.key) {
      entries.delete(entry.message_key);
    }
    entries.set(entry.key, entry);
  }
  const sorted = [...entries.values()].sort(compareEntries);
  return keep === 'older' ? sorted.slice(0, historyWindowLimit) : sorted.slice(-historyWindowLimit);
}

export function createChatChannel(sendFrame: (message: ChatSend) => boolean) {
  let snapshot: ChatSnapshot = {
    connected: false, draft: '', entries: [], pending: null, failure: null, typing: null, typingRevision: 0,
    revision: 0, mixedRevision: 0,
  };
  let requestId = 0;
  let draftRevision = 0;
  let noticeSerial = 0;
  let historyAllowed = true;
  let pendingTimer: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<() => void>();

  function clearPendingTimer() {
    clearTimeout(pendingTimer);
    pendingTimer = undefined;
  }

  function update(patch: Partial<ChatSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listen of listeners) listen();
  }

  function reject(pending: PendingSend, reason: string, uncertain: boolean) {
    clearPendingTimer();
    update({ pending: null, failure: { reason, text: pending.text, uncertain } });
  }

  function invalidateMixedHistory() {
    update({ revision: snapshot.revision + 1, mixedRevision: snapshot.mixedRevision + 1 });
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    setDraft(draft: string) {
      draftRevision += 1;
      update({ draft });
    },
    send() {
      const text = snapshot.draft.trim();
      if (!historyAllowed || !text || !snapshot.connected || snapshot.pending) return false;
      const pending = { text, request_id: ++requestId, draftRevision };
      update({ pending, failure: null });
      if (sendFrame({ text, request_id: pending.request_id })) {
        // 超过 20s 未收到 accepted/error 则解除发送锁死，提示用户核对记录。
        clearPendingTimer();
        pendingTimer = setTimeout(() => {
          pendingTimer = undefined;
          if (snapshot.pending?.request_id === pending.request_id) {
            reject(pending, '等待入队确认超时，未能确认这句话是否收到。请先查看聊天记录。', true);
          }
        }, PENDING_TIMEOUT_MS);
        return true;
      }
      reject(pending, '还没连上，稍等一下再发。', false);
      return false;
    },
    connectionChanged(connected: boolean) {
      if (snapshot.connected === connected) return;
      const pending = snapshot.pending;
      update({ connected, typing: null });
      if (!connected && pending) reject(pending, '连接断开，未能确认这句话是否收到。请先查看聊天记录。', true);
      if (connected) invalidateMixedHistory();
    },
    receive(frame: ChatFrame) {
      if (!historyAllowed) return;
      const pending = snapshot.pending;
      if (frame.type === 'accepted') {
        if (!pending || frame.request_id !== pending.request_id || !frame.message_key) return;
        clearPendingTimer();
        const entry: ChatEntry = {
          key: frame.message_key,
          message_key: frame.message_key,
          time: new Date().toISOString(),
          who: 'user',
          channel: 'web',
          content: pending.text,
        };
        update({ pending: null, draft: pending.draftRevision === draftRevision ? '' : snapshot.draft,
          entries: mergeEntries(snapshot.entries, [entry]) });
      } else if (frame.type === 'error') {
        if (pending && frame.request_id === pending.request_id) {
          reject(pending, frame.detail ?? '服务没有收下这句话。', frame.code === 'core_timeout');
        }
        else if (frame.request_id === undefined && frame.detail) {
          update({ failure: { reason: frame.detail, text: '', uncertain: false } });
        }
      } else if (typeof frame.content === 'string' && snapshot.connected) {
        const key = frame.delivery_key ?? (frame.id === undefined ? `live:${++noticeSerial}` : `record:${frame.id}`);
        const entry: ChatEntry = { key, time: frame.time ?? new Date().toISOString(), who: frame.type === 'reply' ? 'me' : 'system',
          sender: frame.sender, channel: frame.channel ?? '', content: frame.content, notice: frame.type === 'notice' };
        update({ entries: mergeEntries(snapshot.entries, [entry]) });
      }
    },
    event(event: { topic: string; data?: unknown }) {
      if (!historyAllowed) return;
      if (event.topic === 'chat') update({ revision: snapshot.revision + 1 });
      if (event.topic === 'resync') {
        update({ typing: null, typingRevision: snapshot.typingRevision + 1 });
        invalidateMixedHistory();
      }
      if (event.topic === 'inbox') {
        const route = (event.data as { conversation?: { platform?: string; kind?: string; temporary_group_id?: string } })?.conversation;
        if (!route || (route.platform === 'qq' && route.kind === 'private' && !route.temporary_group_id)) {
          invalidateMixedHistory();
        }
      }
      if (event.topic === 'console') {
        const section = (event.data as { section?: string })?.section;
        if (section === 'people' || section === 'config') invalidateMixedHistory();
      }
      if (event.topic === 'round' && event.data && typeof event.data === 'object' && 'active' in event.data) {
        update({ typing: event.data.active === true && 'web' in event.data && event.data.web === true });
      }
    },
    acknowledge(entries: ChatEntry[]) {
      const archived = new Set<string>();
      for (const entry of entries) {
        archived.add(entry.key);
        if (entry.message_key) archived.add(entry.message_key);
      }
      const remaining = snapshot.entries.filter(entry => !archived.has(entry.key) && (!entry.message_key || !archived.has(entry.message_key)));
      if (remaining.length !== snapshot.entries.length) update({ entries: remaining });
    },
    historyAccess(allowed: boolean) {
      if (historyAllowed === allowed) return;
      historyAllowed = allowed;
      if (allowed) return;
      clearPendingTimer();
      draftRevision += 1;
      update({ draft: '', entries: [], pending: null, failure: null, typing: null });
    },
  };
}

export type ChatChannel = ReturnType<typeof createChatChannel>;
