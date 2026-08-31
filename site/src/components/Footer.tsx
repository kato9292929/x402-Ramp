import { LogoMark } from './Logo'
import { LICENSE_URL, REPO_URL } from '../lib'

export function Footer() {
  return (
    <footer style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>
      <div className="shell px-5 sm:px-8 py-14 sm:py-16">
        <div className="flex flex-wrap items-center justify-between gap-6">
          <div className="flex items-center gap-2.5">
            <LogoMark />
            <span className="font-heading text-[0.95rem] leading-none" style={{ fontWeight: 800 }}>
              x402{' '}
              <span style={{ fontWeight: 600, opacity: 0.75 }}>Accounting Bridge</span>
            </span>
          </div>
          <nav className="flex items-center gap-7 text-sm font-medium">
            <a
              href={REPO_URL}
              target="_blank"
              rel="noreferrer noopener"
              className="transition-opacity hover:opacity-100"
              style={{ opacity: 0.78 }}
            >
              GitHub
            </a>
            <a
              href={LICENSE_URL}
              target="_blank"
              rel="noreferrer noopener"
              className="transition-opacity hover:opacity-100"
              style={{ opacity: 0.78 }}
            >
              MIT License
            </a>
          </nav>
        </div>

        <p
          className="mt-10 max-w-[680px] text-[0.8rem] leading-[1.75]"
          style={{ opacity: 0.6 }}
        >
          A proof of concept built against public specifications (x402, freee / Money Forward
          APIs). Runs on sample data; amounts, accounts and tax treatment are unverified samples,
          not accounting or tax advice. Not affiliated with, endorsed by, or connected to Ramp,
          freee, Money Forward, or Coinbase.
        </p>
      </div>
    </footer>
  )
}
