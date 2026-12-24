import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AuthCard } from '../components/AdminAuth'

vi.mock('../api', () => ({
  post: vi.fn(),
  api: vi.fn(),
  patch: vi.fn(),
}))

describe('AuthCard', () => {
  it('validates the strengthened password input before submission', async () => {
    const user = userEvent.setup()
    render(<AuthCard onUser={vi.fn()} fail={vi.fn()} />)

    await user.click(screen.getByRole('button', { name: 'Sign up' }))
    await user.type(screen.getByPlaceholderText('CricketFan99'), 'Test Fan')
    await user.type(screen.getByPlaceholderText('fan@example.com'), 'fan@example.com')
    const password = screen.getByPlaceholderText('••••••••')
    expect(password).toHaveAttribute('minlength', '8')

    await user.type(password, 'Password123!')
    expect(password).toHaveValue('Password123!')
  })

  it('shows login mode by default', () => {
    render(<AuthCard onUser={vi.fn()} fail={vi.fn()} />)
    expect(screen.getByRole('heading', { name: 'Fan Login' })).toBeInTheDocument()
  })
})
