import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { runActiveRequest } from '../../lib/wait';
import { chatHistoryDenied, chatHistoryKey, latestHistory, readChatPage, recoverHistory, type ChatHistory } from './chat-history';
import type { ChatChannel } from './chat-state';

const backgroundDelayMs = 250;

export function useChatHistory(channel: ChatChannel, revision: number) {
  const client = useQueryClient();
  const [paging, setPaging] = useState(false);
  const [pageError, setPageError] = useState<unknown>();
  const pageRequest = useRef<AbortController | null>(null);
  const backgroundTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [visible, setVisible] = useState(() => !document.hidden);
  const attempted = useRef(-1);

  const query = useQuery({
    queryKey: chatHistoryKey,
    refetchOnMount: () => client.getQueryData<ChatHistory>(chatHistoryKey)?.readingOlder ? 'always' : true,
    queryFn: async ({ signal }) => {
      const current = client.getQueryData<ChatHistory>(chatHistoryKey);
      const { revision: targetRevision, mixedRevision } = channel.getSnapshot();
      try {
        const data = current && !current.readingOlder && !chatHistoryDenied(client.getQueryState(chatHistoryKey)?.error)
          ? await recoverHistory(current, signal, mixedRevision) : await latestHistory(signal, mixedRevision);
        signal.throwIfAborted();
        return data;
      } finally {
        // A cancelled read can resume. A failed read waits for retry or a new event.
        if (!signal.aborted) attempted.current = targetRevision;
      }
    },
  });
  const denied = chatHistoryDenied(query.error);
  const data = denied ? undefined : query.data;

  useEffect(() => {
    const visibilityChanged = () => setVisible(!document.hidden);
    document.addEventListener('visibilitychange', visibilityChanged);
    return () => {
      pageRequest.current?.abort();
      clearTimeout(backgroundTimer.current);
      document.removeEventListener('visibilitychange', visibilityChanged);
    };
  }, []);

  useEffect(() => {
    if (data) channel.acknowledge(data.entries);
  }, [channel, data]);

  useEffect(() => {
    if (paging || query.isFetching || denied || !data || data.readingOlder || !visible) {
      clearTimeout(backgroundTimer.current);
      backgroundTimer.current = undefined;
      return;
    }
    if (attempted.current === revision || backgroundTimer.current !== undefined) return;
    backgroundTimer.current = setTimeout(() => {
      backgroundTimer.current = undefined;
      void query.refetch({ cancelRefetch: false });
    }, backgroundDelayMs);
  }, [data, denied, paging, query.isFetching, query.refetch, revision, visible]);

  async function page(target: 'older' | 'latest', beforeWrite?: () => void) {
    if (pageRequest.current || !data) return;
    const controller = new AbortController();
    pageRequest.current = controller;
    setPaging(true);
    setPageError(undefined);
    try {
      await runActiveRequest(() => readChatPage(client, target, controller.signal, beforeWrite,
        channel.getSnapshot().mixedRevision));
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
