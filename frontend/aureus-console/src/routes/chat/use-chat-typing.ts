import { useEffect, useState } from 'react';
import { apiData } from '../../lib/api';

const typingIntervalMs = 3_000;

export function useChatTyping(connected: boolean, liveTyping: boolean | null, revision: number) {
  const [visible, setVisible] = useState(() => !document.hidden);
  const [typing, setTyping] = useState(false);

  useEffect(() => {
    const onVisibility = () => setVisible(!document.hidden);
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);

  useEffect(() => {
    if (!visible || !connected || liveTyping !== null) return;
    let stopped = false;
    let request: AbortController | undefined;
    let next: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      const controller = new AbortController();
      request = controller;
      const deadline = setTimeout(() => controller.abort(), typingIntervalMs);
      try {
        const status = await apiData<{ typing: boolean }>('/api/chat/typing', { signal: controller.signal });
        if (!stopped) setTyping(status.typing === true);
      } catch {
        if (!stopped) setTyping(false);
      } finally {
        clearTimeout(deadline);
        if (!stopped) next = setTimeout(refresh, typingIntervalMs);
      }
    }
    void refresh();
    return () => {
      stopped = true;
      request?.abort();
      clearTimeout(next);
      setTyping(false);
    };
  }, [connected, liveTyping, revision, visible]);

  return connected && visible && (liveTyping ?? typing);
}
