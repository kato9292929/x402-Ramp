import { Reveal, Section } from './Section'

const POINTS = [
  {
    title: 'Spend control before signing',
    body: 'Per-transaction / per-category / per-cost-center limits are checked in a wrapper in front of the payment client; over the limit, no signature is produced.',
  },
  {
    title: 'Books, not just logs',
    body: "Every payment becomes a balanced double-entry journal (decimal amounts) and exports to your accounting software's column format; swap the mapping, no code change.",
  },
  {
    title: 'Monthly reconciliation',
    body: 'Who spent, on what, how much, with limit utilization and violation counts. The non-executed records are the evidence the control held.',
  },
]

export function Why() {
  return (
    <Section id="why" eyebrow="Why" title="Three things it does that a log file does not.">
      <div className="mt-12 sm:mt-16 grid gap-px" style={{ background: 'rgba(25,40,55,0.14)' }}>
        {POINTS.map((p, i) => (
          <Reveal key={p.title} index={i}>
            <div
              className="grid gap-x-10 gap-y-3 py-8 sm:py-10 sm:grid-cols-[auto_minmax(0,1fr)]"
              style={{ background: 'var(--color-bg)' }}
            >
              <span
                className="font-heading text-[0.95rem] leading-none pt-[3px]"
                style={{ color: 'var(--color-accent)', fontWeight: 800 }}
              >
                0{i + 1}
              </span>
              <div className="max-w-[640px]">
                <h3 className="h-item">{p.title}</h3>
                <p className="body-copy mt-3">{p.body}</p>
              </div>
            </div>
          </Reveal>
        ))}
      </div>
    </Section>
  )
}
