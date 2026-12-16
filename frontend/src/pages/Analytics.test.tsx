import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import Analytics from './Analytics'
import type { ReportResult, ReportTemplate } from '../types/analytics'
import { expectNoAxeViolations, json, mockFetch } from '../test/helpers'

const months = {
  name: 'months',
  kind: 'int' as const,
  description: 'Look back this many months; 0 means all time.',
  default: 0,
  minimum: 0,
  maximum: 60,
}

const templates: ReportTemplate[] = [
  {
    id: 'denial_rate_by_reason',
    title: 'Claim denial rate by reason',
    description: 'Denied claims per denial code.',
    params: [months],
    columns: [
      { key: 'reason_code', label: 'Denial code', kind: 'text' },
      { key: 'denied', label: 'Denied claims', kind: 'number' },
      { key: 'denial_rate', label: 'Share of all claims', kind: 'percent' },
    ],
    chart: { label: 'reason_code', value: 'denial_rate' },
  },
  {
    id: 'top_services_by_cost',
    title: 'Top services by cost',
    description: 'Procedures ranked by cost.',
    params: [
      {
        name: 'metric',
        kind: 'choice',
        description: 'Which amount to rank by.',
        default: 'allowed',
        choices: ['allowed', 'plan_paid', 'member_resp'],
      },
      months,
    ],
    columns: [
      { key: 'code', label: 'Code', kind: 'text' },
      { key: 'total', label: 'Total', kind: 'money' },
    ],
    chart: { label: 'code', value: 'total' },
  },
]

function report(id: string, values: Record<string, string | number>): ReportResult {
  const template = templates.find((t) => t.id === id)!
  const rows =
    id === 'denial_rate_by_reason'
      ? [
          { reason_code: 'PA_MISSING', denied: 23, denial_rate: 0.0575 },
          { reason_code: 'NOT_COVERED', denied: 10, denial_rate: 0.025 },
        ]
      : [
          { code: '70553', total: values.metric === 'plan_paid' ? 4100 : 52340.5 },
          { code: '99213', total: 9800 },
        ]
  return { ...template, template: id, values, rows, synthetic_data: true }
}

function setup(options: { forbidden?: boolean } = {}) {
  document.cookie = 'ma_csrf=test-csrf-token'
  const fetchMock = mockFetch({
    '/api/analytics/templates': () =>
      options.forbidden
        ? json({ detail: 'Not allowed for this account.' }, 403)
        : json({ templates, synthetic_data: true }),
    '/api/analytics/reports': (path) => {
      const url = new URL(path, 'http://test')
      const id = url.pathname.split('/').pop()!
      return json(report(id, Object.fromEntries(url.searchParams)))
    },
    '/api/analytics/ask': () =>
      json({
        matched: true,
        chosen_by: 'groq:test-model',
        report: report('top_services_by_cost', { metric: 'plan_paid', months: 12 }),
      }),
  })
  const view = render(
    <main>
      <Analytics />
    </main>,
  )
  return { fetchMock, ...view }
}

describe('Staff analytics page', () => {
  it('shows every report as a chart with an exact-values table, with no axe violations', async () => {
    const { container } = setup()

    const denial = (await screen.findByRole('heading', { name: 'Claim denial rate by reason' }))
      .parentElement!
    await within(denial).findByRole('img', { name: /Claim denial rate by reason/ })
    expect(within(denial).getByRole('img').getAttribute('aria-label')).toContain('PA MISSING: 5.8%')

    const table = within(denial).getByRole('table', { name: 'Claim denial rate by reason' })
    expect(
      within(table).getByRole('columnheader', { name: 'Share of all claims' }),
    ).toBeInTheDocument()
    expect(within(table).getByText('5.8%')).toBeInTheDocument()

    const cost = screen.getByRole('heading', { name: 'Top services by cost' }).parentElement!
    await within(cost).findByText('$52,340.50')
    await expectNoAxeViolations(container)
  })

  it('re-runs a report with the chosen filter values', async () => {
    const { fetchMock } = setup()
    const cost = (await screen.findByRole('heading', { name: 'Top services by cost' }))
      .parentElement!
    await within(cost).findByText('$52,340.50')

    await userEvent.selectOptions(within(cost).getByLabelText('Rank by'), 'plan_paid')
    await userEvent.selectOptions(within(cost).getByLabelText('Period'), '12')

    await within(cost).findByText('$4,100.00')
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls).toContain('/api/analytics/reports/top_services_by_cost?metric=plan_paid&months=12')
  })

  it('asks a question and shows the report the AI picked', async () => {
    const { fetchMock, container } = setup()
    await screen.findByRole('heading', { name: 'Top services by cost' })

    await userEvent.type(
      screen.getByLabelText('Analytics question'),
      'Which services cost the plan most this year?',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))

    expect(await screen.findByText(/Chosen by groq:test-model/)).toBeInTheDocument()
    expect(screen.getByText(/rank by plan paid, period 12/i)).toBeInTheDocument()

    const call = fetchMock.mock.calls.find(([u]) => String(u) === '/api/analytics/ask')!
    expect(call[1]!.method).toBe('POST')
    expect(new Headers(call[1]!.headers).get('X-CSRF-Token')).toBe('test-csrf-token')
    expect(JSON.parse(String(call[1]!.body))).toEqual({
      question: 'Which services cost the plan most this year?',
    })
    await waitFor(() => expect(screen.getAllByRole('img').length).toBeGreaterThan(2))
    await expectNoAxeViolations(container)
  })

  it('shows an accessible error when the account is not an admin', async () => {
    const { container } = setup({ forbidden: true })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Staff analytics is for administrators only.',
    )
    await expectNoAxeViolations(container)
  })
})
