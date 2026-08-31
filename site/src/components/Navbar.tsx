import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Menu, X } from 'lucide-react'
import { Logo } from './Logo'

const LINKS = ['Vault', 'Plans', 'Install', 'News', 'Help']

const EASE = [0.22, 1, 0.36, 1] as const

function PrimaryButton({ className = '' }: { className?: string }) {
  return (
    <button
      type="button"
      className={`rounded-full px-5 py-2.5 text-sm font-semibold text-white ${className}`}
      style={{ background: 'var(--color-accent)' }}
    >
      Start For Free
    </button>
  )
}

function SecondaryButton({ className = '' }: { className?: string }) {
  return (
    <button
      type="button"
      className={`rounded-full px-5 py-2.5 text-sm font-semibold ${className}`}
      style={{ background: 'var(--color-login-bg)', color: 'var(--color-text)' }}
    >
      Sign In
    </button>
  )
}

export function Navbar() {
  const [open, setOpen] = useState(false)

  return (
    <>
      <nav className="relative z-10 mx-auto flex w-full max-w-[1280px] items-center justify-between px-5 py-4 sm:px-8 sm:py-5">
        <a href="#" className="flex shrink-0 items-center" aria-label="VaultShield home">
          <Logo />
        </a>

        <div className="hidden items-center gap-8 md:flex">
          {LINKS.map((label) => (
            <a
              key={label}
              href="#"
              className="text-sm font-medium opacity-80 transition-opacity hover:opacity-100"
              style={{ color: 'var(--color-text)' }}
            >
              {label}
            </a>
          ))}
        </div>

        <div className="hidden items-center gap-3 md:flex">
          <PrimaryButton />
          <SecondaryButton />
        </div>

        <button
          type="button"
          aria-label="Open menu"
          onClick={() => setOpen(true)}
          className="-mr-1 p-1 md:hidden"
          style={{ color: 'var(--color-text)' }}
        >
          <Menu size={26} />
        </button>
      </nav>

      <AnimatePresence>
        {open && (
          <>
            <motion.div
              key="backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.3 }}
              onClick={() => setOpen(false)}
              className="fixed inset-0 z-40 md:hidden"
              style={{
                background: 'rgba(25,40,55,0.35)',
                backdropFilter: 'blur(4px)',
                WebkitBackdropFilter: 'blur(4px)',
              }}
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
                background: '#CFC8C5',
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
                  <X size={24} />
                </button>
              </div>

              <div style={{ height: 1, background: 'rgba(25,40,55,0.12)' }} />

              <div className="flex flex-col gap-5 px-5 pt-6">
                {LINKS.map((label, i) => (
                  <motion.a
                    key={label}
                    href="#"
                    onClick={() => setOpen(false)}
                    initial={{ opacity: 0, x: 18 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: 0.18 + i * 0.07, duration: 0.4, ease: EASE }}
                    className="text-xl font-semibold"
                    style={{ color: 'var(--color-text)' }}
                  >
                    {label}
                  </motion.a>
                ))}
              </div>

              <div className="mt-auto flex flex-col gap-3 p-5">
                <PrimaryButton className="w-full" />
                <SecondaryButton className="w-full" />
              </div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  )
}
