/** Observe only the surface's CSS exit, never a child effect or a layout transition. */
export function observeOverlayExit(element: HTMLElement, finish: () => void) {
  const exit = element.getAnimations?.().find(animation =>
    'animationName' in animation && animation.playState === 'running')
  if (!exit) {
    finish()
    return
  }

  let current = true
  const settle = () => {
    if (current) finish()
  }
  // Changing the theme or motion preference cancels the CSS animation.
  void exit.finished.then(settle, settle)
  return () => { current = false }
}
