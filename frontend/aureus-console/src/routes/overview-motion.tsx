import { useEffect, useId, useLayoutEffect, useRef } from 'react';
import type { ReactNode, RefObject } from 'react';
import './overview-tile.css';

const sparkPositions = [[3, 3], [9, 1], [18, 0], [25, 3], [28, 9], [27, 18], [25, 25], [19, 27], [10, 26], [3, 24], [1, 17], [1, 10]];

function placeSpark(star: SVGUseElement) {
  const occupied = Array.from(star.parentElement!.querySelectorAll('use'));
  const available = sparkPositions.filter(([left, top]) => !occupied.some(other => other.x.baseVal.value === left && other.y.baseVal.value === top));
  const [left, top] = available[Math.floor(Math.random() * available.length)];
  star.setAttribute('x', String(left));
  star.setAttribute('y', String(top));
}

export function StatusEmitter({ state }: { state: 'idle' | 'thinking' | 'paused' | 'unknown' }) {
  const id = useId();
  const sparks = useRef<SVGGElement>(null);
  useEffect(() => {
    if (state === 'thinking') sparks.current?.querySelectorAll('use').forEach(placeSpark);
  }, [state]);
  return <svg className="ov-emitter ui-anim-overview" data-motion-slot="ambient-orbit" data-state={state} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <defs>
      <path id={`${id}-star`} d="M15 6h2v4h1v2h2v2h2v1h4v2h-4v1h-2v2h-2v2h-1v4h-2v-4h-1v-2h-2v-2h-2v-1H6v-2h4v-1h2v-2h2v-2h1Z" />
      <path id={`${id}-rail`} d="M8 8h2V7h2V6h2V5h4v1h2v1h2v1h2v1h-2V8h-2V7h-2V6h-4v1h-2v1h-2v1H8Z" />
      <path id={`${id}-broken`} d="M22 4h4v2h-4zM27 7h2v4h-2z" />
      <path id={`${id}-spark`} d="M1 0h1v2H1zM0 2h1v1H0zM2 2h1v1H2zM1 3h1v2H1z" />
    </defs>
    {[0, 90, 180, 270].map(angle => <g key={angle} transform={`rotate(${angle} 16 16)`}>
      <use className="ov-idle-arc" href={`#${id}-rail`} /><use className="ov-unknown-arc" href={`#${id}-broken`} />
    </g>)}
    <g className="ov-thought-stars" ref={sparks}>
      {[[3, 3], [27, 18], [10, 26]].map(([left, top]) => <use key={left} className="ov-thought-star" href={`#${id}-spark`} x={left} y={top}
        onAnimationIteration={event => placeSpark(event.currentTarget)} />)}
    </g>
    <g className="ov-star-body"><use href={`#${id}-star`} y="1" fill="var(--star-edge)" /><use href={`#${id}-star`} fill="currentColor" />
      <path fill="var(--star-glint)" d="M15 11h1v4h-1v1h-4v-1h3v-1h1Z" /></g>
  </svg>;
}

export function OverviewTile({ children, className = '', label }: {
  children: ReactNode; className?: string; label?: string;
}) {
  const slot = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const node = slot.current!;
    let frame = 0;
    const measure = () => {
      frame = 0;
      node.style.setProperty('--ov-span', String(Math.max(1, Math.ceil((node.offsetHeight + 18) / 26))));
    };
    measure();
    const observer = new ResizeObserver(() => {
      if (!frame) frame = requestAnimationFrame(measure);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);
  return <article className={`ov-slot ${className}`} ref={slot} role={label ? 'region' : undefined}
    aria-label={label}><div className="ov-face">{children}</div></article>;
}

export function useOverviewTilt(page: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const root = page.current!;
    const surface = root.closest<HTMLElement>('.console-route') ?? root;
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let pointer: { x: number; y: number } | null = null;
    let frame = 0;
    function paint() {
      frame = 0;
      root.classList.toggle('ov-tracking', Boolean(pointer));
      const tiles = [...root.querySelectorAll<HTMLElement>('.ov-slot')];
      const angles = tiles.map(tile => {
        if (!pointer) return '';
        const rect = tile.getBoundingClientRect();
        const dx = pointer.x - rect.x - rect.width / 2, dy = pointer.y - rect.y - rect.height / 2;
        const distance = Math.hypot(Math.max(0, Math.abs(dx) - rect.width / 2), Math.max(0, Math.abs(dy) - rect.height / 2));
        if (!rect.width || !rect.height || distance >= 480) return '';
        const fraction = 1 - distance / 480;
        const horizontal = dx * 2 / rect.width, vertical = dy * 2 / rect.height;
        const angle = Math.min(8, 1800 / rect.width) * fraction ** 2 * (3 - 2 * fraction) / Math.max(1, Math.hypot(horizontal, vertical));
        return `rotateX(${(-vertical * angle).toFixed(2)}deg) rotateY(${(horizontal * angle).toFixed(2)}deg)`;
      });
      tiles.forEach((tile, index) => tile.style.setProperty('--ov-tilt', angles[index]));
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(paint); }
    function clear() { if (pointer) { pointer = null; schedule(); } }
    function track(event: PointerEvent) {
      if (!event.isPrimary) return;
      if (event.pointerType === 'touch' || motion.matches) { clear(); return; }
      pointer = { x: event.clientX, y: event.clientY };
      schedule();
    }
    function scroll() { if (pointer) schedule(); }
    surface.addEventListener('pointerover', track);
    surface.addEventListener('pointermove', track);
    surface.addEventListener('pointerleave', clear);
    surface.addEventListener('pointercancel', clear);
    surface.addEventListener('scroll', scroll, { passive: true });
    motion.addEventListener('change', clear);
    window.addEventListener('blur', clear);
    return () => {
      surface.removeEventListener('pointerover', track);
      surface.removeEventListener('pointermove', track);
      surface.removeEventListener('pointerleave', clear);
      surface.removeEventListener('pointercancel', clear);
      surface.removeEventListener('scroll', scroll);
      motion.removeEventListener('change', clear);
      window.removeEventListener('blur', clear);
      cancelAnimationFrame(frame);
    };
  }, [page]);
}
