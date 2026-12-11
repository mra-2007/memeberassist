export interface RefillResult {
  drug_name: string
  last_fill: string
  next_due: string
  days_until_due: number
  status: 'overdue' | 'due_today' | 'due_soon' | 'upcoming'
}

interface Props {
  refills: RefillResult[]
}

export default function RefillCards({ refills }: Props) {
  return (
    <section className="mt-3 space-y-3">
      <h3 className="text-sm font-semibold text-slate-700">Medication refill schedule</h3>

      {refills.length === 0 && <p className="text-sm text-slate-500">No refill schedules found.</p>}

      {refills.map((refill, index) => (
        <article
          key={`${refill.drug_name}-${index}`}
          className="rounded-xl border border-slate-200 bg-white p-4"
        >
          <h4 className="text-sm font-semibold text-slate-800">{refill.drug_name}</h4>

          <p className="mt-2 text-xs text-slate-600">Last filled: {refill.last_fill}</p>

          <p className="mt-1 text-xs text-slate-600">Next refill: {refill.next_due}</p>

          <span
            className={`mt-3 inline-block rounded-full px-3 py-1 text-xs font-medium ${
              refill.status === 'overdue'
                ? 'bg-red-50 text-red-700'
                : refill.status === 'upcoming'
                  ? 'bg-teal-50 text-teal-700'
                  : 'bg-amber-50 text-amber-800'
            }`}
          >
            {refill.days_until_due < 0
              ? `Overdue by ${Math.abs(refill.days_until_due)} days`
              : refill.days_until_due === 0
                ? 'Due today'
                : `Due in ${refill.days_until_due} days`}
          </span>
        </article>
      ))}

      <p className="text-xs text-slate-500">
        Synthetic refill schedules, not dosing instructions. Confirm refill availability with your
        pharmacy.
      </p>
    </section>
  )
}
