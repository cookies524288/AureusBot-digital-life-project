import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { ChatEntry } from './chat-state';

const nearBottom = 36;

export function useChatScroll(entries: ChatEntry[], readingOlder: boolean) {
  const log = useRef<HTMLDivElement>(null);
  const contents = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [atTop, setAtTop] = useState(false);
  const anchor = useRef<{ key: string; offset: number } | undefined>(undefined);
  const scrollRaf = useRef<number | undefined>(undefined);

  const capturePosition = useCallback(() => {
    const area = log.current;
    if (!area) return;
    setAtTop(area.scrollTop <= 4 || area.scrollHeight <= area.clientHeight + 4);
    const top = area.getBoundingClientRect().top;
    follow.current = area.scrollHeight - area.clientHeight - area.scrollTop <= nearBottom;
    const row = [...area.querySelectorAll<HTMLElement>('[data-chat-entry]')]
      .find(element => element.getBoundingClientRect().bottom > top);
    anchor.current = row?.dataset.chatEntry ? { key: row.dataset.chatEntry,
      offset: row.getBoundingClientRect().top - top } : undefined;
  }, []);

  // 滚动事件用 rAF 节流，避免高频触发布局测量。
  const recordPosition = useCallback(() => {
    if (scrollRaf.current !== undefined) return;
    scrollRaf.current = requestAnimationFrame(() => {
      scrollRaf.current = undefined;
      capturePosition();
    });
  }, [capturePosition]);

  useEffect(() => () => {
    if (scrollRaf.current !== undefined) cancelAnimationFrame(scrollRaf.current);
  }, []);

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
    if (!anchor.current) return;
    const previous = anchor.current;
    const row = area.querySelector(`[data-chat-entry="${CSS.escape(previous.key)}"]`);
    if (row) area.scrollTop += row.getBoundingClientRect().top - area.getBoundingClientRect().top - previous.offset;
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

  return { atTop, log, contents, recordPosition, capturePosition, followLatest };
}
