import { useLayoutEffect, useRef, useState } from 'react';
import { captureMessageAnchor, restoreMessageAnchor, type MessageAnchor } from '../../ui/message-anchor';
import { clearFeedSpace, restoreShorterFeed } from '../../ui/Templates';
import type { ChatEntry } from './chat-state';

const nearBottom = 36;

export function useChatScroll(entries: ChatEntry[], readingOlder: boolean, denied: boolean) {
  const log = useRef<HTMLDivElement>(null);
  const contents = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [atTop, setAtTop] = useState(false);
  const anchor = useRef<MessageAnchor | undefined>(undefined);
  const position = useRef({ top: 0, bottom: 0 });

  // ResizeObserver and incoming messages can run before the next animation frame.
  function capturePosition() {
    const area = log.current;
    if (!area) return;
    setAtTop(area.scrollTop <= 4 || area.scrollHeight <= area.clientHeight + 4);
    const top = area.scrollTop;
    position.current = { top, bottom: Math.max(0, area.scrollHeight - area.clientHeight - top) };
    follow.current = position.current.bottom <= nearBottom;
    anchor.current = captureMessageAnchor(area);
  }

  function followLatest() {
    follow.current = true;
  }

  useLayoutEffect(() => {
    const area = log.current;
    if (!area) return;
    const selected = document.getSelection();
    if (denied || (!readingOlder && follow.current &&
        !(selected && !selected.isCollapsed && selected.containsNode(area, true)))) {
      clearFeedSpace(area);
      area.scrollTop = area.scrollHeight;
    } else if (!restoreShorterFeed(area, position.current)) {
      restoreMessageAnchor(area, anchor.current);
    }
    capturePosition();
  }, [entries, readingOlder, denied]);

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
