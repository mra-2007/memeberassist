import axe from 'axe-core'
import { expect, vi } from 'vitest'

/**
 * Run axe-core on a rendered tree and fail with a readable list of violations.
 *
 * `color-contrast` is off only because jsdom does no layout or painting, so axe
 * cannot read real colours here; contrast is checked in a real browser.
 */
export async function expectNoAxeViolations(container: Element): Promise<void> {
  const results = await axe.run(container, {
    rules: { 'color-contrast': { enabled: false } },
  })
  const summary = results.violations.map(
    (v) =>
      `${v.id} (${v.impact ?? 'n/a'}): ${v.help} -> ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`,
  )
  expect(summary).toEqual([])
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

type Handler = (url: string, init: RequestInit | undefined) => Response | Promise<Response>

/**
 * Replace `fetch` with a router of path -> handler. Unknown paths get a 404 so
 * a test never reaches the network. Returns the mock to inspect calls.
 */
export function mockFetch(routes: Record<string, Handler>) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const path = url.replace(/^https?:\/\/[^/]+/, '')
    const key = Object.keys(routes)
      .sort((a, b) => b.length - a.length)
      .find(
        (route) => path === route || path.startsWith(`${route}?`) || path.startsWith(`${route}/`),
      )
    if (!key) return json({ detail: 'Not found' }, 404)
    return routes[key]!(path, init)
  })
  vi.stubGlobal('fetch', mock)
  return mock
}

/** A server-sent-events response, one `data:` block per event. */
export function sse(events: unknown[]): Response {
  const encoder = new TextEncoder()
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`))
      }
      controller.close()
    },
  })
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}
