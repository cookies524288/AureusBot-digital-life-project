import { afterEach, expect, test, vi } from "vitest";

import {
  findScrollContainer,
  installSmoothScrolling,
  isSteppedWheel,
} from "./smooth-scroll";

class ElementFixture {
  isConnected = true;
  parentElement: ElementFixture | null = null;
  scrollTop = 0;
  scrollLeft = 0;
  scrollHeight = 600;
  scrollWidth = 600;
  clientHeight = 100;
  clientWidth = 100;
  style = {
    overflowY: "auto",
    overflowX: "auto",
    overscrollBehaviorY: "auto",
    overscrollBehaviorX: "auto",
  };
  excluded = false;
  closest() {
    return this.excluded ? this : null;
  }
  scrollTo(options: ScrollToOptions) {
    this.scrollTop = options.top ?? this.scrollTop;
    this.scrollLeft = options.left ?? this.scrollLeft;
  }
}

function setup(reduced = false) {
  vi.stubGlobal("Element", ElementFixture);
  vi.stubGlobal("HTMLElement", ElementFixture);
  vi.stubGlobal("getComputedStyle", (element: ElementFixture) => element.style);
  const preference = {
    matches: reduced,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  };
  vi.stubGlobal("matchMedia", () => preference);
  let nextFrame = 0;
  const callbacks = new Map<number, FrameRequestCallback>();
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callbacks.set(++nextFrame, callback);
    return nextFrame;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => callbacks.delete(id));
  const listeners = new Map<string, EventListener>();
  const root = {
    addEventListener: (name: string, listener: EventListener) =>
      listeners.set(name, listener),
    removeEventListener: vi.fn(),
  };
  const element = new ElementFixture();
  const dispose = installSmoothScrolling(root as unknown as Document);

  function wheel(options: Partial<WheelEvent> = {}) {
    const event = {
      target: element,
      deltaY: 120,
      deltaX: 0,
      deltaMode: 0,
      shiftKey: false,
      ctrlKey: false,
      metaKey: false,
      defaultPrevented: false,
      preventDefault: vi.fn(),
      ...options,
    };
    listeners.get("wheel")?.(event as unknown as Event);
    return event;
  }

  function tick(time = 16) {
    const [id, callback] = [...callbacks.entries()][0] ?? [];
    if (callback) {
      callbacks.delete(id as number);
      callback(time);
    }
  }

  return { element, preference, callbacks, root, dispose, wheel, tick };
}

afterEach(() => vi.unstubAllGlobals());

test("容器查找支持边界链、overscroll 截断与横向滚动", () => {
  const { element } = setup();
  const outer = new ElementFixture();
  element.parentElement = outer;
  element.scrollTop = 500;
  expect(findScrollContainer(element as unknown as Element, "y", 120)).toBe(
    outer,
  );
  element.style.overscrollBehaviorY = "contain";
  expect(
    findScrollContainer(element as unknown as Element, "y", 120),
  ).toBeUndefined();
  expect(findScrollContainer(element as unknown as Element, "y", -120)).toBe(
    element,
  );
  expect(findScrollContainer(element as unknown as Element, "x", 120)).toBe(
    element,
  );
});

test("外部滚动条或业务保位改写位置时取消剩余惯性", () => {
  const { element, callbacks, wheel, tick } = setup();
  wheel();
  tick();
  expect(element.scrollTop).toBeGreaterThan(0);
  expect(element.scrollTop).toBeLessThan(120);
  wheel();
  expect(callbacks.size).toBe(1);
  element.scrollTop = 400;
  tick();
  expect(element.scrollTop).toBe(400);
  expect(callbacks.size).toBe(0);
});

test("卸载中的旧容器立即停止惯性，不继续写入阅读位置", () => {
  const { element, callbacks, wheel, tick, dispose } = setup();
  wheel();
  tick();
  const position = element.scrollTop;
  expect(position).toBeGreaterThan(0);
  element.isConnected = false;
  tick();
  expect(element.scrollTop).toBe(position);
  expect(callbacks.size).toBe(0);
  dispose();
});

test("Ctrl/Meta 缩放及高精度触控板滚动不被接管", () => {
  const { wheel, callbacks } = setup();
  expect(wheel({ ctrlKey: true }).preventDefault).not.toHaveBeenCalled();
  expect(wheel({ metaKey: true }).preventDefault).not.toHaveBeenCalled();
  expect(wheel({ deltaY: 1.5 }).preventDefault).not.toHaveBeenCalled();
  expect(callbacks.size).toBe(0);
  expect(isSteppedWheel({ deltaMode: 1, deltaY: 3 } as WheelEvent)).toBe(true);
});

test("减少动态偏好下保留原生滚动并卸载监听", () => {
  const { wheel, callbacks, dispose, root, preference } = setup(true);
  expect(wheel().preventDefault).not.toHaveBeenCalled();
  expect(callbacks.size).toBe(0);
  dispose();
  expect(root.removeEventListener).toHaveBeenCalledTimes(3);
  expect(preference.removeEventListener).toHaveBeenCalledOnce();
});
