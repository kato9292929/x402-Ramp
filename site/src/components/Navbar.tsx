import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Menu, X } from 'lucide-react'
import { Logo } from './Logo'
import { CtaButton } from './CtaButton'
import { EASE, REPO_URL } from '../lib'

const LINKS = [
  { label: 'Overview', href: '#top' },
  { label: 'How it works', href: '#how-it-works' },
  { label: 'Status', href: '#status' },
  { label: 'GitHub', href: REPO_URL },
]

function isExternal(href: string) {
  return href.startsWith('http')
}

export function Navbar() {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    document.body.style.overflow = open ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [open])

  return (
    <>
      <header className="relative z-30 shell flex items-center justify-between px-5 sm:px-8 py-4 sm:py-5">
        <Logo tone="light" />

        <nav className="hidden md:flex items-center gap-8">
          {LINKS.map((l) => (
            <a
              key={l.label}
              href={l.href}
              {...(isExternal(l.href) ? { target: '_blank', rel: 'noreferrer noopener' } : {})}
              className="text-sm font-medium transition-opacity hover:opacity-100"
              style={{ color: 'var(--color-on-dark)', opacity: 0.78 }}
            >
              {l.label}
            </a>
          ))}
        </nav>

        <div className="hidden md:flex items-center gap-3">
          <a
            href="#quickstart"
            className="rounded-full px-5 py-2.5 text-sm font-semibold transition-transform hover:scale-[1.03]"
            style={{ background: 'var(--color-bg)', color: 'var(--color-text)' }}
          >
            Quickstart
          </a>
          <a
            href={REPO_URL}
            target="_blank"
            rel="noreferrer noopener"
            className="rounded-full px-5 py-2.5 text-sm font-semibold text-white transition-transform hover:scale-[1.03]"
            style={{ background: 'var(--color-accent)' }}
          >
            View on GitHub
          </a>
        </div>

        <button
          type="button"
          aria-label="Open menu"
          onClick={() => setOpen(true)}
          className="md:hidden -mr-1 p-1"
          style={{ color: 'var(--color-on-dark)' }}
        >
          <Menu size={26} strokeWidth={2} />
        </button>
      </header>

      <AnimatePresence>
        {open && (
          <>
            <motion.div
              key="scrim"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.3 }}
              onClick={() => setOpen(false)}
              className="fixed inset-0 z-40 md:hidden"
              style={{ background: 'rgba(25,40,55,0.35)', backdropFilter: 'blur(4px)' }}
            />
            <motion.aside
              key="sheet"
              initial={{ x: '100%' }}
              animate={{ x: 0 }}
              exit={{ x: '100%' }}
              transition={{ duration: 0.45, ease: EASE }}
              className="fixed right-0 top-0 z-50 flex flex-col md:hidden"
              style={{
                width: 'min(88vw, 360px)',
                height: '100dvh',
                background: 'var(--color-bg)',
                boxShadow: '-12px 0 48px rgba(25,40,55,0.18)',
              }}
            >
              <div className="flex items-center justify-between px-5 py-4">
                <Logo />
                <button
                  type="button"
                  aria-label="Close menu"
                  onClick={() => setOpen(false)}
                  className="p-1"
                  style={{ color: 'var(--color-text)' }}
                >
                  <X size={24} strokeWidth={2} />
                </button>
              </div>

              <div style={{ height: 1, background: 'rgba(25,40,55,0.12)' }} />

              <nav className="flex flex-col px-5 pt-6 gap-5">
                {LINKS.map((l, i) => (
                  <motion.a
                    key={l.label}
                    href={l.href}
                    {...(isExternal(l.href)
                      ? { target: '_blank', rel: 'noreferrer noopener' }
                      : {})}
                    onClick={() => setOpen(false)}
                    initial={{ opacity: 0, x: 18 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: 0.18 + i * 0.07, duration: 0.4, ease: EASE }}
                    className="font-heading text-xl"
                    style={{ color: 'var(--color-text)', fontWeight: 600 }}
                  >
                    {l.label}
                  </motion.a>
                ))}
              </nav>

              <div className="mt-auto p-5">
                <CtaButton href={REPO_URL} fullWidth />
              </div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  )
}
