/**
 * Test set-up: jest-dom matchers, plus the browser APIs jsdom lacks that the
 * app uses (charts measure their container, motion watches the viewport).
 */
import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
  cleanup()
  document.cookie = 'ma_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT'
})

class SizedResizeObserver {
  private readonly callback: ResizeObserverCallback
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
  }
  observe(target: Element) {
    const entry = { target, contentRect: { width: 640, height: 256 } } as ResizeObserverEntry
    this.callback([entry], this as unknown as ResizeObserver)
  }
  unobserve() {}
  disconnect() {}
}

class NoopIntersectionObserver {
  readonly root = null
  readonly rootMargin = ''
  readonly thresholds = []
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}

vi.stubGlobal('ResizeObserver', SizedResizeObserver)
vi.stubGlobal('IntersectionObserver', NoopIntersectionObserver)

Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: (query: string) => ({
    // Reduced motion on: no animation timers in tests.
    matches: query.includes('prefers-reduced-motion'),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }),
})

Element.prototype.scrollIntoView = function scrollIntoView() {}
window.scrollTo = (() => {}) as typeof window.scrollTo
