import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import Chat from './Chat'
import type { User } from '../types/auth'
import type { DoneEvent } from '../types/chat'
import { expectNoAxeViolations, json, mockFetch, sse } from '../test/helpers'

const member: User = {
  username: 'member.demo',
  display_name: 'Maria Lopez',
  role: 'member',
  synthetic: true,
  plan_name: 'Silver PPO (synthetic)',
}

const REPLY = 'Yes. An MRI is covered after your deductible, with 20% coinsurance.'

const done: DoneEvent = {
  type: 'done',
  message_id: 41,
  conversation_id: 7,
  reply: REPLY,
  path: 'answered',
  intent: 'coverage',
  sources: [],
  handoff_id: null,
  offer_human: false,
  can_expand: false,
  trace: {},
}

function setup(chat: (path: string, init: RequestInit | undefined) => Response) {
  document.cookie = 'ma_csrf=test-csrf-token'
  const fetchMock = mockFetch({ '/api/chat': chat, '/api/auth/me': () => json({ user: member }) })
  // The chat header links to other pages, so it renders inside a router as in the app.
  const view = render(
    <MemoryRouter>
      <Chat user={member} signOut={vi.fn().mockResolvedValue(undefined)} error={null} />
    </MemoryRouter>,
  )
  return { fetchMock, ...view }
}

describe('Chat', () => {
  it('has no axe violations before a message is sent', async () => {
    const { container } = setup(() => sse([done]))
    expect(screen.getByLabelText('Your question')).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })

  it('sends a message and shows the streamed reply', async () => {
    const { fetchMock, container } = setup(() =>
      sse([
        { type: 'stage', label: 'Searching your plan documents' },
        { type: 'delta', text: 'Yes. An MRI is covered ' },
        { type: 'delta', text: 'after your deductible, with 20% coinsurance.' },
        done,
      ]),
    )

    await userEvent.type(screen.getByLabelText('Your question'), 'Is an MRI covered?')
    await userEvent.click(screen.getByRole('button', { name: 'Send message' }))

    expect(await screen.findByText(REPLY)).toBeInTheDocument()
    expect(screen.getByText('Is an MRI covered?')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue('')

    const call = fetchMock.mock.calls.find(([url]) => String(url) === '/api/chat')
    expect(call).toBeDefined()
    const init = call![1]!
    expect(init.method).toBe('POST')
    expect(new Headers(init.headers).get('X-CSRF-Token')).toBe('test-csrf-token')
    expect(JSON.parse(String(init.body))).toMatchObject({
      message: 'Is an MRI covered?',
      conversation_id: null,
    })

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Helpful answer' })).toBeVisible(),
    )
    await expectNoAxeViolations(container)
  })

  it('shows the server error when the message is refused', async () => {
    setup(() => json({ detail: 'Too many messages. Please wait a moment.' }, 429))
    await userEvent.type(screen.getByLabelText('Your question'), 'Hello')
    await userEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(await screen.findByText(/Too many messages/)).toBeInTheDocument()
  })
})
