import { useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { Reveal, Section } from './Section'

const COMMANDS = `pip install -r requirements.txt
PYTHONPATH=src python3 -m x402_ramp run-all`

export function Quickstart() {
  const [copied, setCopied] = useState(false)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(COMMANDS)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      /* clipboard unavailable — the commands are selectable either way */
    }
  }

  return (
    <Section id="quickstart" eyebrow="Quickstart" title="Run the sample ledger in two commands.">
      <Reveal index={1} className="mt-10 sm:mt-12">
        <div
          className="relative max-w-[820px] overflow-x-auto rounded-xl"
          style={{ background: 'var(--color-text)' }}
        >
          <button
            type="button"
            onClick={copy}
            aria-label="Copy commands"
            className="absolute right-3 top-3 rounded-lg p-2 transition-opacity hover:opacity-100"
            style={{ color: 'var(--color-bg)', opacity: 0.55 }}
          >
            {copied ? <Check size={16} /> : <Copy size={16} />}
          </button>
          <pre
            className="px-5 py-6 sm:px-7 sm:py-7 font-mono text-[0.82rem] sm:text-[0.9rem] leading-[1.9]"
            style={{ color: 'var(--color-bg)' }}
          >
            <code>
              <span style={{ opacity: 0.4 }}>$ </span>pip install -r requirements.txt{'\n'}
              <span style={{ opacity: 0.4 }}>$ </span>PYTHONPATH=src python3 -m x402_ramp run-all
            </code>
          </pre>
        </div>
      </Reveal>

      <Reveal index={2}>
        <p className="mt-6 max-w-[620px] text-[0.85rem] leading-relaxed" style={{ opacity: 0.65 }}>
          Spend policy lives in <code className="font-mono">config/</code> — limits, category and
          cost-center maps, and the export column format. No thresholds hard-coded, no secrets in
          the repo.
        </p>
      </Reveal>
    </Section>
  )
}
