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
  revision: number;
};

export const historyWindowLimit = 500;

export function storedEntry(record: ChatRecord): ChatEntry {
  return { ...record, key: record.delivery_key ?? record.message_key ?? `record:${record.id}` };
}

export function mergeEntries(current: ChatEntry[], incoming: ChatEntry[], keep: 'older' | 'latest' = 'latest') {
  const entries = new Map(current.map(entry => [entry.key, entry]));
  for (const entry of incoming) entries.set(entry.key, entry);
  const sorted = [...entries.values()].sort((left, right) =>
    Date.parse(left.time) - Date.parse(right.time) ||
    (left.id !== undefined && right.id !== undefined ? left.id - right.id : 0));
  return keep === 'older' ? sorted.slice(0, historyWindowLimit) : sorted.slice(-historyWindowLimit);
}

export function createChatChannel(sendFrame: (message: ChatSend) => boolean) {
  let snapshot: ChatSnapshot = {
    connected: false, draft: '', entries: [], pending: null, failure: null, typing: null, revision: 0,
  };
  let requestId = 0;
  let draftRevision = 0;
  let noticeSerial = 0;
  let historyAllowed = true;
  const listeners = new Set<() => void>();

  function update(patch: Partial<ChatSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listen of listeners) listen();
  }

  function reject(pending: PendingSend, reason: string, uncertain: boolean) {
    update({ pending: null, failure: { reason, text: pending.text, uncertain } });
  }

  function invalidateHistory() {
    update({ revision: snapshot.revision + 1 });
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
      if (sendFrame({ text, request_id: pending.request_id })) return true;
      reject(pending, '还没连上，稍等一下再发。', false);
      return false;
    },
    connectionChanged(connected: boolean) {
      if (snapshot.connected === connected) return;
      const pending = snapshot.pending;
      update({ connected, typing: null });
      if (!connected && pending) reject(pending, '连接断开，未能确认这句话是否收到。请先查看聊天记录。', true);
      if (connected) invalidateHistory();
    },
    receive(frame: ChatFrame) {
      if (!historyAllowed) return;
      const pending = snapshot.pending;
      if (frame.type === 'accepted') {
        if (!pending || frame.request_id !== pending.request_id || !frame.message_key) return;
        const entry: ChatEntry = { key: frame.message_key, time: new Date().toISOString(), who: 'user', channel: 'web', content: pending.text };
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
      if (event.topic === 'chat' || event.topic === 'resync') invalidateHistory();
      if (event.topic === 'round' && event.data && typeof event.data === 'object' && 'active' in event.data) {
        update({ typing: event.data.active === true && 'web' in event.data && event.data.web === true });
      }
    },
    acknowledge(entries: ChatEntry[]) {
      const archived = new Set(entries.map(entry => entry.key));
      const remaining = snapshot.entries.filter(entry => !archived.has(entry.key));
      if (remaining.length !== snapshot.entries.length) update({ entries: remaining });
    },
    historyAccess(allowed: boolean) {
      if (historyAllowed === allowed) return;
      historyAllowed = allowed;
      if (allowed) return;
      draftRevision += 1;
      update({ draft: '', entries: [], pending: null, failure: null, typing: null });
    },
  };
}

export type ChatChannel = ReturnType<typeof createChatChannel>;
