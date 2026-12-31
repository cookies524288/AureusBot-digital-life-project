import { useLayoutEffect, useRef, type UIEvent } from 'react'

import { captureMessageAnchor, restoreMessageAnchor, type MessageAnchor } from './message-anchor'
import { clearFeedSpace, restoreShorterFeed } from './Templates'

const latestThreshold = 80
const warmScreens = 1.5

function readingPosition(list: HTMLElement) {
  const top = list.scrollTop
  const bottom = Math.max(0, list.scrollHeight - list.clientHeight - top)
  const nearLatest = bottom <= latestThreshold
  return { top, bottom, nearLatest, anchor: nearLatest ? undefined : captureMessageAnchor(list) }
}

function hasSelection(list: HTMLElement) {
  const selection = document.getSelection()
  return selection && !selection.isCollapsed && (list.contains(selection.anchorNode) || list.contains(selection.focusNode))
}

/** One instance per mounted conversation. Follow the tail only while the reader is there. */
export function useThreadAnchor(revision: unknown, typing: boolean, warmOlder?: () => void) {
  const bodyRef = useRef<HTMLDivElement>(null)
  const feedRef = useRef<HTMLDivElement>(null)
  const position = useRef<ReturnType<typeof readingPosition> | undefined>(undefined)
  const before = useRef<MessageAnchor | undefined>(undefined)

  useLayoutEffect(() => {
    const list = bodyRef.current
    if (!list) return
    if (revision === undefined) {
      clearFeedSpace(list)
      position.current = undefined
      before.current = undefined
      return
    }
    if (before.current) {
      clearFeedSpace(list)
      restoreMessageAnchor(list, before.current)
      before.current = undefined
    } else if ((!position.current || position.current.nearLatest) && !hasSelection(list)) {
      clearFeedSpace(list)
      list.scrollTo({ top: list.scrollHeight, behavior: 'instant' })
    } else if (position.current && !restoreShorterFeed(list, position.current)
        && !restoreMessageAnchor(list, position.current.anchor)) {
      list.scrollTo({ top: position.current.top, behavior: 'instant' })
    }
    position.current = readingPosition(list)
  }, [revision, typing])

  useLayoutEffect(() => {
    const list = bodyRef.current
    const feed = feedRef.current
    if (!list || !feed) return
    const observer = new ResizeObserver(() => {
      if (before.current) return
      if (position.current?.nearLatest && !hasSelection(list)) {
        list.scrollTo({ top: list.scrollHeight, behavior: 'instant' })
      } else restoreMessageAnchor(list, position.current?.anchor)
      position.current = readingPosition(list)
    })
    observer.observe(list)
    observer.observe(feed)
    return () => observer.disconnect()
  }, [revision !== undefined])

  function beforePrepend() {
    const list = bodyRef.current
    if (list) before.current = captureMessageAnchor(list)
  }

  function onScroll({ currentTarget }: UIEvent<HTMLDivElement>) {
    position.current = readingPosition(currentTarget)
    if (currentTarget.scrollTop <= currentTarget.clientHeight * warmScreens) warmOlder?.()
  }

  return { bodyRef, feedRef, beforePrepend, onScroll }
}
