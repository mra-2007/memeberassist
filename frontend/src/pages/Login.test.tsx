import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import Login from './Login'
import type { LoginRequest, User } from '../types/auth'
import { expectNoAxeViolations, json, mockFetch } from '../test/helpers'

const accounts = [
  { username: 'member.demo', display_name: 'Maria Lopez', role: 'member' },
  { username: 'admin.demo', display_name: 'Admin Demo', role: 'admin' },
]

const user: User = {
  username: 'member.demo',
  display_name: 'Maria Lopez',
  role: 'member',
  synthetic: true,
}

function setup(error: string | null = null) {
  mockFetch({ '/api/auth/demo-accounts': () => json({ accounts }) })
  const signIn = vi.fn<(c: LoginRequest) => Promise<User>>().mockResolvedValue(user)
  const view = render(<Login signIn={signIn} error={error} />)
  return { signIn, ...view }
}

describe('Login', () => {
  it('has no axe violations, with the demo accounts loaded', async () => {
    const { container } = setup()
    await screen.findByRole('button', { name: /Admin Demo/ })
    await expectNoAxeViolations(container)
  })

  it('signs in with the typed username and password', async () => {
    const { signIn } = setup()
    const submit = screen.getByRole('button', { name: /sign in/i })
    expect(submit).toBeDisabled()

    await userEvent.type(screen.getByLabelText('Username'), '  member.demo ')
    await userEvent.type(screen.getByLabelText('Password'), 'secret-pass')
    expect(submit).toBeEnabled()
    await userEvent.click(submit)

    await waitFor(() =>
      expect(signIn).toHaveBeenCalledWith({ username: 'member.demo', password: 'secret-pass' }),
    )
    await waitFor(() => expect(screen.getByLabelText('Password')).toHaveValue(''))
  })

  it('fills the username from a demo account and can show the password', async () => {
    setup()
    await userEvent.click(await screen.findByRole('button', { name: /Admin Demo/ }))
    expect(screen.getByLabelText('Username')).toHaveValue('admin.demo')
    expect(screen.getByRole('button', { name: /Admin Demo/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    const password = screen.getByLabelText('Password')
    expect(password).toHaveAttribute('type', 'password')
    await userEvent.click(screen.getByRole('button', { name: 'Show password' }))
    expect(password).toHaveAttribute('type', 'text')
  })

  it('announces a sign-in error and stays accessible', async () => {
    const { container } = setup('Invalid username or password.')
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid username or password.')
    await screen.findByRole('button', { name: /Admin Demo/ })
    await expectNoAxeViolations(container)
  })
})
