import { useEffect } from "react";

const reducedMotionQuery = "(prefers-reduced-motion: reduce)";
const wheelLinePixels = 32;
const settlingTime = 45;
const finishDistance = 0.5;

type Axis = "x" | "y";
type Motion = {
  element: HTMLElement;
  axis: Axis;
  target: number;
  written: number;
  time: number;
};

function position(element: HTMLElement, axis: Axis) {
  return axis === "y" ? element.scrollTop : element.scrollLeft;
}

function limit(element: HTMLElement, axis: Axis) {
  return axis === "y"
    ? element.scrollHeight - element.clientHeight
    : element.scrollWidth - element.clientWidth;
}

/** 浏览器不提供设备类型，保守只接管行/页单位及常见整格鼠标脉冲。 */
export function isSteppedWheel(event: WheelEvent): boolean {
  return (
    event.deltaMode !== 0 ||
    (Math.abs(event.deltaY || event.deltaX) >= 80 &&
      Number.isInteger(event.deltaY) &&
      Number.isInteger(event.deltaX) &&
      (event.deltaY || event.deltaX) % 40 === 0)
  );
}

/** 最近的滚动区域到边缘后，按原生 overscroll 链继续向外查找。 */
export function findScrollContainer(
  target: Element,
  axis: Axis,
  delta: number,
): HTMLElement | undefined {
  for (
    let element: Element | null = target;
    element;
    element = element.parentElement
  ) {
    if (!(element instanceof HTMLElement)) continue;
    const style = getComputedStyle(element);
    const overflow = axis === "y" ? style.overflowY : style.overflowX;
    if (!/^(auto|scroll)$/.test(overflow) || limit(element, axis) <= 0)
      continue;
    const current = position(element, axis);
    if (delta < 0 ? current > 0 : current < limit(element, axis))
      return element;
    const overscroll =
      axis === "y" ? style.overscrollBehaviorY : style.overscrollBehaviorX;
    if (overscroll === "contain" || overscroll === "none") return undefined;
  }
  return undefined;
}

/** D329：控制器只在鼠标脉冲期间排帧，业务定位和直接操控立即撤销目标。 */
export function installSmoothScrolling(root: Document = document): () => void {
  const preference = matchMedia(reducedMotionQuery);
  let motion: Motion | undefined;
  let frame = 0;

  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    motion = undefined;
  }

  function tick(time: number) {
    frame = 0;
    const active = motion;
    if (!active || !active.element.isConnected) return stop();
    const current = position(active.element, active.axis);
    if (Math.abs(current - active.written) > finishDistance) return stop();
    const target = Math.max(
      0,
      Math.min(active.target, limit(active.element, active.axis)),
    );
    const step = 1 - Math.exp(-Math.min(time - active.time, 64) / settlingTime);
    const next =
      Math.abs(target - current) <= finishDistance
        ? target
        : current + (target - current) * step;
    active.element.scrollTo({
      [active.axis === "y" ? "top" : "left"]: next,
      behavior: "instant",
    });
    active.written = position(active.element, active.axis);
    active.time = time;
    if (Math.abs(target - active.written) <= finishDistance) return stop();
    frame = requestAnimationFrame(tick);
  }

  function wheel(event: WheelEvent) {
    const target = event.target;
    if (
      preference.matches ||
      event.defaultPrevented ||
      event.ctrlKey ||
      event.metaKey ||
      !(target instanceof Element) ||
      !isSteppedWheel(event) ||
      target.closest(
        "select, option, :disabled, [readonly], [data-dragging], [data-scroll-native], .flow-board",
      )
    ) {
      stop();
      return;
    }
    const axis: Axis =
      event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)
        ? "x"
        : "y";
    const raw = axis === "x" ? event.deltaX || event.deltaY : event.deltaY;
    const element = findScrollContainer(target, axis, raw);
    if (!element) return stop();
    const delta =
      raw *
      (event.deltaMode === 1
        ? wheelLinePixels
        : event.deltaMode === 2
          ? element.clientHeight
          : 1);
    event.preventDefault();
    const current = position(element, axis);
    if (
      !motion ||
      motion.element !== element ||
      motion.axis !== axis ||
      Math.abs(current - motion.written) > finishDistance
    ) {
      stop();
      motion = {
        element,
        axis,
        target: current,
        written: current,
        time: 0,
      };
    }
    motion.target = Math.max(
      0,
      Math.min(motion.target + delta, limit(element, axis)),
    );
    if (!frame) frame = requestAnimationFrame(tick);
  }

  root.addEventListener("wheel", wheel, { passive: false });
  root.addEventListener("pointerdown", stop, true);
  root.addEventListener("keydown", stop, true);
  preference.addEventListener("change", stop);
  return () => {
    stop();
    root.removeEventListener("wheel", wheel);
    root.removeEventListener("pointerdown", stop, true);
    root.removeEventListener("keydown", stop, true);
    preference.removeEventListener("change", stop);
  };
}

export function useSmoothScrolling(enabled = true) {
  useEffect(() => enabled ? installSmoothScrolling() : undefined, [enabled]);
}
