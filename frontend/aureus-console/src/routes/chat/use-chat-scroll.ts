import { useLayoutEffect, useRef, useState } from 'react';
import { captureMessageAnchor, restoreMessageAnchor, type MessageAnchor } from '../../ui/message-anchor';
import type { ChatEntry } from './chat-state';

const nearBottom = 36;

export function useChatScroll(entries: ChatEntry[], readingOlder: boolean) {
  const log = useRef<HTMLDivElement>(null);
  const contents = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [atTop, setAtTop] = useState(false);
  const anchor = useRef<MessageAnchor | undefined>(undefined);

  // ResizeObserver and incoming messages can run before the next animation frame.
  function capturePosition() {
    const area = log.current;
    if (!area) return;
    setAtTop(area.scrollTop <= 4 || area.scrollHeight <= area.clientHeight + 4);
    follow.current = area.scrollHeight - area.clientHeight - area.scrollTop <= nearBottom;
    anchor.current = captureMessageAnchor(area);
  }

  function followLatest() {
    follow.current = true;
  }

  useLayoutEffect(() => {
    const area = log.current;
    if (!area) return;
    const selected = document.getSelection();
    if (!readingOlder && follow.current && !(selected && !selected.isCollapsed && selected.containsNode(area, true))) {
      area.scrollTop = area.scrollHeight;
      return;
    }
    restoreMessageAnchor(area, anchor.current);
  }, [entries, readingOlder]);

  useLayoutEffect(() => {
    const area = log.current;
    const body = contents.current;
    if (!area || !body) return;
    const observer = new ResizeObserver(() => {
      setAtTop(area.scrollTop <= 4 || area.scrollHeight <= area.clientHeight + 4);
      if (readingOlder || !follow.current) return;
      const selected = document.getSelection();
      if (!selected || selected.isCollapsed || !selected.containsNode(area, true)) area.scrollTop = area.scrollHeight;
    });
    observer.observe(body);
    observer.observe(area);
    return () => observer.disconnect();
  }, [readingOlder]);

  return { atTop, log, contents, capturePosition, followLatest };
}
