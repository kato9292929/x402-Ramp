/**
 * Project mark: two angular halves meeting at a gap — an "x" split by the
 * boundary the spend limit sits on, with the checked payment in the middle.
 */
export function LogoMark({ className = '', size = 28 }: { className?: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <path
        d="M7 6 L14 16 L7 26"
        stroke="currentColor"
        strokeWidth="3.2"
        strokeLinecap="square"
      />
      <path
        d="M25 6 L18 16 L25 26"
        stroke="currentColor"
        strokeWidth="3.2"
        strokeLinecap="square"
      />
      <rect x="14.4" y="14.4" width="3.2" height="3.2" fill="var(--color-accent)" />
    </svg>
  )
}

export function Logo({ tone = 'dark' }: { tone?: 'dark' | 'light' }) {
  const color = tone === 'light' ? 'var(--color-on-dark)' : 'var(--color-text)'
  return (
    <a href="#top" className="flex items-center gap-2.5 shrink-0" style={{ color }}>
      <LogoMark />
      <span
        className="font-heading text-[0.95rem] tracking-tight leading-none"
        style={{ fontWeight: 800 }}
      >
        x402{' '}
        <span style={{ fontWeight: 600, opacity: 0.75 }}>Accounting Bridge</span>
      </span>
    </a>
  )
}
