import { describe, expect, it, vi } from 'vitest';
import type { ChatSend } from '../../lib/ws';
import { createChatChannel, mergeEntries, storedEntry, type ChatEntry } from './chat-state';

describe('private chat state', () => {
  it('orders by receipt microseconds before the source and local identifier', () => {
    const row = (id: number, fraction: string) => storedEntry({ id, channel: id < 0 ? 'qq' : 'terminal',
      time: `2026-12-28T00:00:00.${fraction}Z`, content: '同样的内容', who: 'user' });
    const rows = [row(-3, '001200'), row(2, '001200'), row(-2, '001200'), row(-1, '001001')];
    expect(mergeEntries(rows, rows).map(entry => entry.id)).toEqual([-1, 2, -2, -3]);
  });

  it('refreshes mixed history on access changes, sync and connection, without waking for groups', () => {
    const chat = createChatChannel(() => true);
    chat.connectionChanged(true);
    chat.event({ topic: 'inbox', data: { conversation: { platform: 'qq', kind: 'group' } } });
    chat.event({ topic: 'inbox', data: { conversation: { platform: 'qq', kind: 'private', temporary_group_id: '1' } } });
    chat.event({ topic: 'console', data: { section: 'models' } });
    expect(chat.getSnapshot()).toMatchObject({ revision: 1, mixedRevision: 1 });
    chat.event({ topic: 'console', data: { section: 'people' } });
    chat.event({ topic: 'console', data: { section: 'config' } });
    chat.event({ topic: 'resync' });
    chat.connectionChanged(false);
    chat.connectionChanged(true);
    expect(chat.getSnapshot()).toMatchObject({ revision: 5, mixedRevision: 5 });
  });

  it('waits for the matching enqueue receipt and preserves an edited draft', () => {
    const send = vi.fn((_message: ChatSend) => true);
    const chat = createChatChannel(send);
    chat.connectionChanged(true);
    chat.setDraft(' first message ');
    expect(chat.send()).toBe(true);
    const sent = send.mock.calls[0]?.[0];
    expect(sent?.text).toBe('first message');
    expect(chat.getSnapshot().entries).toHaveLength(0);
    chat.setDraft('next draft');
    chat.receive({ type: 'accepted', request_id: sent!.request_id + 1, message_key: 'wrong' });
    expect(chat.getSnapshot().pending?.request_id).toBe(sent!.request_id);
    expect(chat.getSnapshot().entries).toHaveLength(0);
    chat.receive({ type: 'accepted', request_id: sent!.request_id, message_key: 'web:1' });
    expect(chat.getSnapshot().draft).toBe('next draft');
    expect(chat.getSnapshot().entries[0]).toMatchObject({ key: 'web:1', content: 'first message' });
  });

  it('does not invent successful delivery after disconnect or timeout', () => {
    const chat = createChatChannel(() => true);
    chat.connectionChanged(true);
    chat.setDraft('maybe sent');
    chat.send();
    chat.connectionChanged(false);
    expect(chat.getSnapshot().pending).toBeNull();
    expect(chat.getSnapshot().entries).toHaveLength(0);
    expect(chat.getSnapshot().draft).toBe('maybe sent');
    expect(chat.getSnapshot().failure).toMatchObject({ uncertain: true, text: 'maybe sent' });
    chat.receive({ type: 'accepted', request_id: 1, message_key: 'late' });
    expect(chat.getSnapshot().entries).toHaveLength(0);
    expect(chat.getSnapshot().draft).toBe('maybe sent');

    chat.connectionChanged(true);
    chat.setDraft('another maybe sent');
    chat.send();
    chat.receive({ type: 'error', request_id: 2, code: 'core_timeout', detail: '已提交，结果未确认，请稍后查看' });
    expect(chat.getSnapshot().entries).toHaveLength(0);
    expect(chat.getSnapshot().failure?.uncertain).toBe(true);
  });

  it('appends realtime content, deduplicates history, and bounds older pages', () => {
    const chat = createChatChannel(() => true);
    chat.connectionChanged(true);
    chat.receive({ type: 'reply', content: 'hello', sender: 'Aureus', delivery_key: '3:1', time: '2026-11-30T12:00:00Z' });
    const reply = chat.getSnapshot().entries[0];
    expect(reply?.who).toBe('me');
    expect(chat.getSnapshot().revision).toBe(1);
    chat.event({ topic: 'chat', data: { id: 4, previous_id: 0, delivery_key: '3:1' } });
    expect(chat.getSnapshot().revision).toBe(2);
    const entries: ChatEntry[] = Array.from({ length: 510 }, (_, index) => ({ key: String(index),
      time: new Date(index * 1000).toISOString(), content: String(index), channel: 'web', who: 'user' }));
    expect(mergeEntries([], entries)).toHaveLength(500);
    expect(mergeEntries(entries, [{ ...entries[0]!, content: 'changed' }], 'older')[0]?.content).toBe('changed');
    chat.acknowledge([{ key: '3:1', time: reply!.time, who: 'me', channel: 'web', content: 'hello' }]);
    expect(chat.getSnapshot().entries).toHaveLength(0);
  });

  it('carries active web typing only and treats notices as system content', () => {
    const chat = createChatChannel(() => true);
    chat.connectionChanged(true);
    chat.event({ topic: 'round', data: { active: true, web: true } });
    expect(chat.getSnapshot().typing).toBe(true);
    chat.event({ topic: 'round', data: { active: true, web: false } });
    expect(chat.getSnapshot().typing).toBe(false);
    chat.receive({ type: 'notice', content: 'kept pending', sender: '系统', channel: 'web' });
    expect(chat.getSnapshot().entries[0]).toMatchObject({ who: 'system', notice: true, content: 'kept pending' });
  });

  it('drops pending state on revocation and does not save late frames for a later grant', () => {
    const chat = createChatChannel(() => true);
    chat.connectionChanged(true);
    chat.setDraft('撤权前的草稿');
    chat.send();
    chat.historyAccess(false);
    chat.receive({ type: 'accepted', request_id: 1, message_key: 'late' });
    chat.receive({ type: 'reply', content: '撤权期间的实时内容' });
    chat.event({ topic: 'round', data: { active: true, web: true } });
    chat.historyAccess(true);
    expect(chat.getSnapshot()).toMatchObject({ entries: [], draft: '', pending: null, typing: null });
  });

  it('times out pending send after 20s and deduplicates accepted message_key against delivery_key records', () => {
    vi.useFakeTimers();
    try {
      const chat = createChatChannel(() => true);
      chat.connectionChanged(true);
      chat.setDraft('timeout test');
      expect(chat.send()).toBe(true);
      vi.advanceTimersByTime(19_999);
      expect(chat.getSnapshot().pending).not.toBeNull();
      vi.advanceTimersByTime(1);
      expect(chat.getSnapshot().pending).toBeNull();
      expect(chat.getSnapshot().failure).toMatchObject({ uncertain: true, text: 'timeout test' });

      chat.setDraft('dedup test');
      chat.send();
      const requestId = chat.getSnapshot().pending!.request_id;
      chat.receive({ type: 'accepted', request_id: requestId, message_key: 'msg:99' });
      expect(chat.getSnapshot().entries).toHaveLength(1);
      const merged = mergeEntries(chat.getSnapshot().entries, [{
        key: 'delivery:99', message_key: 'msg:99', delivery_key: 'delivery:99',
        id: 99, time: '2026-12-04T00:00:00Z', who: 'user', channel: 'web', content: 'dedup test',
      }]);
      expect(merged).toHaveLength(1);
      expect(merged[0]?.key).toBe('delivery:99');
      chat.acknowledge(merged);
      expect(chat.getSnapshot().entries).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });
});


it('丢失开始或结束事件后清空输入覆盖值，后来的轮次优先', () => {
  const chat = createChatChannel(() => true);
  chat.connectionChanged(true);
  for (const active of [true, false]) {
    chat.event({ topic: 'round', data: { active, web: true } });
    expect(chat.getSnapshot().typing).toBe(active);
    const revision = chat.getSnapshot().typingRevision;
    chat.event({ topic: 'resync' });
    expect(chat.getSnapshot()).toMatchObject({ typing: null, typingRevision: revision + 1 });
    chat.event({ topic: 'round', data: { active: !active, web: true } });
    expect(chat.getSnapshot().typing).toBe(!active);
  }
});
