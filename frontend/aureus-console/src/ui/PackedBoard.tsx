import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { useTileTracking } from './Tile';
import { animateReflow } from './motion/controller';
import './packed-board.css';

export interface MasonryPlacement {
  column: number;
  rowStart: number;
  rowSpan: number;
}

const MAX_SETTLE_PASSES = 4;
const PIXEL_TRACK = /^\d+(?:\.\d+)?px$/;

/**
 * Compute 1-based CSS Grid placements that pack each item into the shortest column.
 * Ties prefer the leftmost column so reading order stays predictable.
 */
export function computeMasonryLayout(
  heights: readonly number[],
  columnCount: number,
  gap: number,
): MasonryPlacement[] {
  const safeGap = Math.max(0, Math.round(Number.isFinite(gap) ? gap : 0));
  if (columnCount < 2) {
    return heights.map(height => ({
      column: 1,
      rowStart: 1,
      rowSpan: Math.max(1, Math.ceil(Number.isFinite(height) ? height : 0)),
    }));
  }

  const bottoms = Array.from({ length: columnCount }, () => 0);
  return heights.map(height => {
    let column = 0;
    for (let index = 1; index < bottoms.length; index += 1) {
      if (bottoms[index] < bottoms[column]) column = index;
    }
    const rowStart = bottoms[column] === 0 ? 1 : bottoms[column] + safeGap + 1;
    const rowSpan = Math.max(1, Math.ceil(Number.isFinite(height) ? height : 0));
    bottoms[column] = rowStart - 1 + rowSpan;
    return { column: column + 1, rowStart, rowSpan };
  });
}

function activeColumnCount(board: HTMLElement): number {
  if (board.clientWidth <= 0) return 1;
  const tracks = getComputedStyle(board).gridTemplateColumns.trim();
  if (!tracks || tracks === 'none') return 1;
  let count = 0;
  for (const track of tracks.split(/\s+/)) {
    if (PIXEL_TRACK.test(track) && Number.parseFloat(track) > 0) count += 1;
  }
  return count;
}

function clearChildPlacement(child: HTMLElement): boolean {
  let changed = false;
  for (const name of ['--packed-col', '--packed-row-start', '--packed-row-span'] as const) {
    if (child.style.getPropertyValue(name) !== '') {
      child.style.removeProperty(name);
      changed = true;
    }
  }
  return changed;
}

function setStyleProperty(node: HTMLElement, name: string, value: string): boolean {
  if (node.style.getPropertyValue(name) === value) return false;
  node.style.setProperty(name, value);
  return true;
}

function clearBoardLayout(board: HTMLElement): boolean {
  let changed = false;
  if ('layout' in board.dataset) {
    delete board.dataset.layout;
    changed = true;
  }
  for (const child of Array.from(board.children)) {
    if (child instanceof HTMLElement && clearChildPlacement(child)) changed = true;
  }
  return changed;
}

/**
 * Measure direct children of a packed board and assign masonry grid coordinates.
 * Returns true if any attribute or inline CSS custom property changed.
 */
export function applyPackedLayout(board: HTMLElement): boolean {
  const columns = activeColumnCount(board);
  if (columns < 2) return clearBoardLayout(board);

  const visible: HTMLElement[] = [];
  let changed = false;
  for (const child of Array.from(board.children)) {
    if (!(child instanceof HTMLElement)) continue;
    if (child.hidden || getComputedStyle(child).display === 'none') {
      if (clearChildPlacement(child)) changed = true;
      continue;
    }
    visible.push(child);
  }

  if (board.dataset.layout !== 'masonry') {
    board.dataset.layout = 'masonry';
    changed = true;
  }

  const gap = Math.max(0, Math.round(Number.parseFloat(getComputedStyle(board).columnGap) || 0));
  // Use offsetHeight so hover or entrance transforms do not distort packed row spans.
  const heights = visible.map(child => child.offsetHeight);
  const placements = computeMasonryLayout(heights, columns, gap);
  for (let index = 0; index < visible.length; index += 1) {
    const child = visible[index];
    const placement = placements[index];
    if (setStyleProperty(child, '--packed-col', String(placement.column))) changed = true;
    if (setStyleProperty(child, '--packed-row-start', String(placement.rowStart))) changed = true;
    if (setStyleProperty(child, '--packed-row-span', String(placement.rowSpan))) changed = true;
  }
  return changed;
}

/**
 * Responsive board for independently measured content. On wide viewports it automatically packs every
 * direct child into the shorter column and keeps coordinates synced on resize or DOM updates.
 */
export function PackedBoard({ children }: { children: ReactNode }) {
  const boardRef = useRef<HTMLDivElement>(null);
  useTileTracking(boardRef, 'surface');

  useLayoutEffect(() => {
    const board = boardRef.current;
    if (!board || typeof ResizeObserver === 'undefined' || typeof MutationObserver === 'undefined') return;

    let frame = 0;
    const observed = new Set<HTMLElement>();
    const motion = trackPackedMotion(board);

    const syncObserved = () => {
      const current = new Set<HTMLElement>();
      for (const child of Array.from(board.children)) {
        if (!(child instanceof HTMLElement)) continue;
        current.add(child);
        if (!observed.has(child)) {
          observed.add(child);
          resizeObserver.observe(child);
        }
      }
      for (const node of observed) {
        if (!current.has(node)) {
          resizeObserver.unobserve(node);
          observed.delete(node);
        }
      }
    };

    const settle = () => {
      frame = 0;
      syncObserved();
      // Re-run up to a small cap so column width changes that alter wrapping height settle before paint.
      for (let pass = 0; pass < MAX_SETTLE_PASSES; pass += 1) {
        if (!applyPackedLayout(board)) break;
      }
      motion.update(observed);
    };

    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(settle);
    };

    const resizeObserver = new ResizeObserver(schedule);
    resizeObserver.observe(board);
    // New direct children need coordinates before the next paint.
    const mutationObserver = new MutationObserver(records => {
      if (!records.some(record => record.target === board || record.attributeName === 'open')) return;
      cancelAnimationFrame(frame);
      settle();
    });
    mutationObserver.observe(board, { childList: true, subtree: true, attributes: true, attributeFilter: ['open'] });

    settle();

    return () => {
      motion.dispose();
      resizeObserver.disconnect();
      mutationObserver.disconnect();
      cancelAnimationFrame(frame);
      clearBoardLayout(board);
    };
  }, []);

  return <div className="ui-packed"><div ref={boardRef} className="ui-packed-grid">{children}</div></div>;
}

interface Position {
  x: number
  y: number
}

interface Move extends Position {
  animation: Animation
}

/** 保存排版坐标，避免把悬停倾斜和切页动效算入位移。 */
function trackPackedMotion(board: HTMLElement) {
  const positions = new Map<HTMLElement, Position>()
  const moves = new Map<HTMLElement, Move>()
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
  let width = board.clientWidth

  function stop() {
    for (const move of moves.values()) move.animation.cancel()
    moves.clear()
  }

  function update(cards: Set<HTMLElement>) {
    const enabled = width === board.clientWidth && !reduced.matches &&
      !board.closest('[data-motion-item-enter="instant"]')
    width = board.clientWidth
    if (!enabled) stop()
    for (const card of positions.keys()) {
      if (cards.has(card) && card.offsetWidth) continue
      positions.delete(card)
      moves.get(card)?.animation.cancel()
      moves.delete(card)
    }

    for (const card of cards) {
      if (!card.offsetWidth) continue
      const previous = positions.get(card)
      const next = { x: card.offsetLeft, y: card.offsetTop }
      positions.set(card, next)
      if (!enabled || !previous || (previous.x === next.x && previous.y === next.y)) continue

      let x = previous.x - next.x
      let y = previous.y - next.y
      const move = moves.get(card)
      if (move) {
        // 连续展开或收起时，从上一段补间的当前画面接续。
        const remaining = 1 - (move.animation.effect?.getComputedTiming().progress ?? 1)
        x += move.x * remaining
        y += move.y * remaining
        move.animation.cancel()
        moves.delete(card)
      }
      // 原生折叠动画已逐帧改变行高，避免细小位移反复滞后。
      if (!x && Math.abs(y) < 4) continue
      const animation = animateReflow(card, x, y)
      moves.set(card, { x, y, animation })
      animation.onfinish = () => {
        if (moves.get(card)?.animation === animation) moves.delete(card)
      }
    }
  }

  reduced.addEventListener('change', stop)
  return {
    update,
    dispose() {
      reduced.removeEventListener('change', stop)
      stop()
    },
  }
}
