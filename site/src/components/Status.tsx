import { Reveal, Section } from './Section'

type Tone = 'works' | 'keys' | 'no'

const ROWS: { tag: string; tone: Tone; body: string }[] = [
  {
    tag: 'WORKS',
    tone: 'works',
    body: 'Core pipeline (normalize, spend control, double-entry journal, CSV/JSON export, monthly reconciliation). Runs on the sample ledger; 153 tests green.',
  },
  {
    tag: 'NEEDS KEYS',
    tone: 'keys',
    body: 'x402 signing · freee / MF export: adapters implemented against public specs. Set env vars to connect; unset, they refuse without touching the network.',
  },
  {
    tag: 'NOT SUPPORTED',
    tone: 'no',
    body: 'Ramp: investigated and dropped (no confirmed account eligibility for Japanese entities; no public API to write an external payment as a transaction). Reference implementation only.',
  },
]

const TAG_STYLE: Record<Tone, React.CSSProperties> = {
  works: { background: 'var(--color-accent)', color: '#fff', border: '1px solid transparent' },
  keys: {
    background: 'transparent',
    color: 'var(--color-text)',
    border: '1px solid rgba(25,40,55,0.45)',
  },
  no: {
    background: 'transparent',
    color: 'rgba(25,40,55,0.5)',
    border: '1px dashed rgba(25,40,55,0.35)',
  },
}

export function Status() {
  return (
    <Section id="status" eyebrow="Honest status" title="What runs, what needs keys, what is not supported.">
      <div className="mt-12 sm:mt-16 flex flex-col">
        {ROWS.map((r, i) => (
          <Reveal key={r.tag} index={i}>
            <div
              className="grid gap-x-8 gap-y-3 py-7 sm:grid-cols-[168px_minmax(0,1fr)]"
              style={{ borderTop: '1px solid rgba(25,40,55,0.14)' }}
            >
              <span
                className="inline-flex h-fit w-fit items-center rounded-full px-3 py-1.5 text-[0.68rem] font-semibold tracking-[0.1em]"
                style={TAG_STYLE[r.tone]}
              >
                {r.tag}
              </span>
              <p
                className="body-copy max-w-[640px]"
                style={{ opacity: r.tone === 'no' ? 0.62 : 0.8 }}
              >
                {r.body}
              </p>
            </div>
          </Reveal>
        ))}
      </div>
    </Section>
  )
}
