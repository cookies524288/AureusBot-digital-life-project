import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { apiData } from '../../lib/api';
import { logout, refreshAuth } from '../../lib/auth';
import { createConsoleQueryClient } from '../../lib/query';
import { chatHistoryKey, latestHistory, readChatPage, recoverHistory, type ChatHistory } from './chat-history';
import { createChatChannel, storedEntry } from './chat-state';

function record(id: number, who = 'me', content = `合成消息 ${id}`) {
  return { id, who, content, channel: 'web', time: '2026-11-30T12:00:00Z', message_key: `web:${id}` };
}

function history(id: number): ChatHistory {
  return { entries: [storedEntry(record(id))], cursor: id, hasOlder: true, readingOlder: false };
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>(settle => { resolve = settle; });
  return { promise, resolve };
}

const signal = () => new AbortController().signal;
let client: ReturnType<typeof createConsoleQueryClient>;

beforeEach(async () => {
  client = createConsoleQueryClient();
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ must_change_password: false })));
  await refreshAuth();
});

afterEach(async () => {
  client.clear();
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ok: true })));
  await logout();
  vi.unstubAllGlobals();
});

describe('私聊历史查询和分页权限', () => {
  test('断线后的完整最新页可核对用户消息，但不会补造入队或重发', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json([record(10)]))
      .mockResolvedValueOnce(Response.json([record(12)]))
      .mockResolvedValueOnce(Response.json([record(10), record(11, 'user', '合成待核对'), record(12)]));
    vi.stubGlobal('fetch', fetch);
    const send = vi.fn(() => true);
    const channel = createChatChannel(send);
    channel.connectionChanged(true);
    channel.setDraft('合成待核对');
    channel.send();
    channel.connectionChanged(false);
    const first = await latestHistory(signal());
    const incremental = await recoverHistory(first, signal());
    expect(incremental.entries.map(entry => entry.id)).toEqual([10, 12]);
    client.setQueryData(chatHistoryKey, incremental);
    await readChatPage(client, 'latest', signal());
    expect(client.getQueryData<ChatHistory>(chatHistoryKey)?.entries[1]).toMatchObject({ id: 11, who: 'user' });
    expect(fetch.mock.calls.map(([path]) => path)).toEqual([
      '/api/history?limit=50', '/api/history?limit=201&since_id=10', '/api/history?limit=50',
    ]);
    expect(send).toHaveBeenCalledTimes(1);
    expect(channel.getSnapshot()).toMatchObject({ draft: '合成待核对', entries: [], failure: { uncertain: true } });
  });

  test('后台403之后同一查询对象上的迟到旧页不能复活旧正文', async () => {
    client.setQueryData(chatHistoryKey, history(10));
    const pending = deferredResponse();
    const fetch = vi.fn().mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json({ detail: '合成撤权' }, { status: 403 }));
    vi.stubGlobal('fetch', fetch);
    const beforeWrite = vi.fn();
    const older = readChatPage(client, 'older', signal(), beforeWrite);
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/history?limit=50&before_id=10', expect.anything()));
    await expect(client.fetchQuery({ queryKey: chatHistoryKey, queryFn: () => apiData('/api/history'), staleTime: 0 }))
      .rejects.toMatchObject({ status: 403 });
    pending.resolve(Response.json([record(1)]));
    await older;
    expect(client.getQueryData(chatHistoryKey)).toBeUndefined();
    expect(client.getQueryState(chatHistoryKey)?.error).toMatchObject({ status: 403 });
    expect(beforeWrite).not.toHaveBeenCalled();
  });

  test('分页403清除缓存；普通读失败不清除历史', async () => {
    client.setQueryData(chatHistoryKey, history(10));
    vi.stubGlobal('fetch', vi.fn()
      .mockRejectedValueOnce(new TypeError('合成断网'))
      .mockResolvedValueOnce(Response.json({ detail: '合成撤权' }, { status: 403 })));
    await expect(readChatPage(client, 'older', signal())).rejects.toMatchObject({ status: 0 });
    expect(client.getQueryData<ChatHistory>(chatHistoryKey)?.cursor).toBe(10);
    await readChatPage(client, 'older', signal());
    expect(client.getQueryData(chatHistoryKey)).toBeUndefined();
    expect(client.getQueryState(chatHistoryKey)?.error).toMatchObject({ status: 403 });
  });

  test('已取消的旧页不会覆盖当前消息', async () => {
    client.setQueryData(chatHistoryKey, history(10));
    const pending = deferredResponse();
    const fetch = vi.fn().mockReturnValueOnce(pending.promise);
    vi.stubGlobal('fetch', fetch);
    const controller = new AbortController();
    const older = readChatPage(client, 'older', controller.signal);
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    controller.abort();
    pending.resolve(Response.json([record(1)]));
    await older;
    expect(client.getQueryData<ChatHistory>(chatHistoryKey)?.entries.map(entry => entry.id)).toEqual([10]);
  });
});


test.each([false, true])('恢复聊天遵循服务端增量模式 %s，用户消息和回执只显示一次', async enabled => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({must_change_password: false, incremental_updates: enabled}))
    .mockResolvedValueOnce(Response.json([record(10), record(11, 'user'), record(12)]));
  vi.stubGlobal('fetch', fetch);
  await refreshAuth();
  const result = await recoverHistory(history(10), signal());
  expect(result.entries.map(item => item.id)).toEqual([10, 11, 12]);
  expect(fetch.mock.calls[1][0].includes('since_id=10')).toBe(enabled);
});
