import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { runActiveRequest, useInitialReadWait } from '../../lib/wait';
import { chatHistoryDenied, chatHistoryKey, latestHistory, readChatPage, recoverHistory, type ChatHistory } from './chat-history';
import type { ChatChannel } from './chat-state';

const backgroundDelayMs = 250;

export function useChatHistory(channel: ChatChannel, revision: number) {
  const client = useQueryClient();
  const [paging, setPaging] = useState(false);
  const [pageError, setPageError] = useState<unknown>();
  const pageRequest = useRef<AbortController | null>(null);
  const recovered = useRef(-1);

  const query = useQuery({
    queryKey: chatHistoryKey,
    refetchOnMount: () => client.getQueryData<ChatHistory>(chatHistoryKey)?.readingOlder ? 'always' : true,
    queryFn: async ({ signal }) => {
      const current = client.getQueryData<ChatHistory>(chatHistoryKey);
      recovered.current = channel.getSnapshot().revision;
      const data = current && !current.readingOlder
        ? await recoverHistory(current, signal) : await latestHistory(signal);
      signal.throwIfAborted();
      return data;
    },
  });
  const denied = chatHistoryDenied(query.error);
  const data = denied ? undefined : query.data;
  useInitialReadWait(query.isFetching, data !== undefined);

  useEffect(() => () => pageRequest.current?.abort(), []);

  useEffect(() => {
    if (denied) channel.clear();
    else if (data) channel.acknowledge(data.entries);
  }, [channel, data, denied]);

  useEffect(() => {
    if (paging || query.isFetching || denied || !data || data.readingOlder || recovered.current === revision) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    function schedule() {
      clearTimeout(timer);
      if (!document.hidden) timer = setTimeout(() => void query.refetch({ cancelRefetch: false }), backgroundDelayMs);
    }
    schedule();
    document.addEventListener('visibilitychange', schedule);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', schedule);
    };
  }, [data, denied, paging, query.isFetching, query.refetch, revision]);

  async function page(target: 'older' | 'latest', beforeWrite?: () => void) {
    if (pageRequest.current || !data) return;
    const controller = new AbortController();
    pageRequest.current = controller;
    setPaging(true);
    setPageError(undefined);
    try {
      await runActiveRequest(() => readChatPage(client, target, controller.signal, beforeWrite));
    } catch (error) {
      if (!controller.signal.aborted) setPageError(error);
    } finally {
      if (!controller.signal.aborted) {
        pageRequest.current = null;
        setPaging(false);
      }
    }
  }

  return { data, paging, pending: query.isPending, denied, error: pageError ?? query.error,
    loadOlder: () => page('older'), loadLatest: (beforeWrite: () => void) => page('latest', beforeWrite), retry: () => {
      setPageError(undefined);
      void runActiveRequest(() => query.refetch());
    } };
}
