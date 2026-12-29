import { useEffect, useId, useRef } from 'react';
import './emitter.css';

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
  const pulse = state === 'idle' ? 'glow' : state === 'thinking' ? 'thinking' : undefined
  return <svg className="ui-emitter" data-motion-slot="ambient-orbit" data-state={state} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <defs>
      <path id={`${id}-star`} d="M15 6h2v4h1v2h2v2h2v1h4v2h-4v1h-2v2h-2v2h-1v4h-2v-4h-1v-2h-2v-2h-2v-1H6v-2h4v-1h2v-2h2v-2h1Z" />
      <path id={`${id}-rail`} d="M8 8h2V7h2V6h2V5h4v1h2v1h2v1h2v1h-2V8h-2V7h-2V6h-4v1h-2v1h-2v1H8Z" />
      <path id={`${id}-broken`} d="M22 4h4v2h-4zM27 7h2v4h-2z" />
      <path id={`${id}-spark`} d="M1 0h1v2H1zM0 2h1v1H0zM2 2h1v1H2zM1 3h1v2H1z" />
    </defs>
    {[0, 90, 180, 270].map(angle => <g key={angle} transform={`rotate(${angle} 16 16)`}>
      {state === 'idle' && <use className="ui-idle-arc ui-anim-overview" data-effect="wave" href={`#${id}-rail`} />}
      {state === 'unknown' && <use className="ui-unknown-arc ui-anim-overview" data-effect="seek" href={`#${id}-broken`} />}
    </g>)}
    {state === 'thinking' && <g className="ui-thought-stars" ref={sparks}>
      {[[3, 3], [27, 18], [10, 26]].map(([left, top]) => <use key={left} className="ui-thought-star ui-anim-overview" data-effect="twinkle" href={`#${id}-spark`} x={left} y={top}
        onAnimationIteration={event => placeSpark(event.currentTarget)} />)}
    </g>}
    <g className="ui-anim-overview" data-effect={pulse}><use href={`#${id}-star`} y="1" fill="var(--star-edge)" /><use href={`#${id}-star`} fill="currentColor" />
      <path fill="var(--star-glint)" d="M15 11h1v4h-1v1h-4v-1h3v-1h1Z" /></g>
  </svg>;
}
