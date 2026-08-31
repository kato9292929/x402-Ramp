import { motion, useReducedMotion } from 'framer-motion'
import { Coins, ReceiptText } from 'lucide-react'
import { Navbar } from './Navbar'
import { CtaButton } from './CtaButton'
import { fadeUp, REPO_URL } from '../lib'

const POSTER = `${import.meta.env.BASE_URL}hero-poster.jpg`
const LOOP_MP4 = `${import.meta.env.BASE_URL}hero-loop.mp4`
const LOOP_WEBM = `${import.meta.env.BASE_URL}hero-loop.webm`

const FACTS = [
  'MIT licensed',
  'Python 3.11+',
  '153 tests green',
  'No LLM call in the path',
  'Sample data only',
]

/** Inline glyph sized to the heading. Two of them, each pinned to its own word. */
function HeadingIcon({ icon: Icon }: { icon: typeof Coins }) {
  return (
    <Icon
      aria-hidden="true"
      strokeWidth={1.9}
      className="inline-block align-[-0.1em] ml-[0.18em]"
      style={{ width: '0.72em', height: '0.72em', color: 'var(--color-accent-on-dark)' }}
    />
  )
}

export function Hero() {
  const reduced = useReducedMotion()

  return (
    <section id="top" className="relative w-full min-h-screen overflow-hidden">
      {reduced ? (
        <img
          src={POSTER}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 h-full w-full object-cover"
        />
      ) : (
        <video
          className="absolute inset-0 h-full w-full object-cover"
          poster={POSTER}
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
          aria-hidden="true"
          tabIndex={-1}
        >
          <source src={LOOP_MP4} type="video/mp4" />
          <source src={LOOP_WEBM} type="video/webm" />
        </video>
      )}

      {/* Scrim: a flat darkening pass plus a directional one behind the copy. */}
      <div className="absolute inset-0" style={{ background: 'rgba(9,16,23,0.22)' }} />
      <div
        className="absolute inset-0"
        style={{
          background:
            'linear-gradient(102deg, rgba(9,16,23,0.88) 0%, rgba(9,16,23,0.64) 46%, rgba(9,16,23,0.06) 100%)',
        }}
      />

      <div className="relative z-20 flex min-h-screen flex-col">
        <Navbar />

        <div
          className="shell flex flex-1 flex-col justify-center px-5 sm:px-8 pb-16"
          style={{ paddingTop: 'clamp(40px, 8vw, 72px)' }}
        >
          <motion.p
            custom={0}
            initial="hidden"
            animate="visible"
            variants={fadeUp}
            className="inline-flex w-fit self-start items-center rounded-full px-3.5 py-1.5 text-[0.72rem] font-semibold tracking-wide"
            style={{
              color: 'var(--color-on-dark)',
              background: 'rgba(242,242,238,0.10)',
              border: '1px solid rgba(242,242,238,0.18)',
            }}
          >
            Open-source proof of concept · MIT
          </motion.p>

          <motion.h1
            custom={0}
            initial="hidden"
            animate="visible"
            variants={fadeUp}
            className="h-display mt-6 max-w-[780px]"
            style={{ color: 'var(--color-on-dark)' }}
          >
            Put agent per-call{' '}
            <span className="whitespace-nowrap">
              payments
              <HeadingIcon icon={Coins} />
            </span>{' '}
            on the{' '}
            <span className="whitespace-nowrap">
              books
              <HeadingIcon icon={ReceiptText} />.
            </span>
          </motion.h1>

          <motion.p
            custom={1}
            initial="hidden"
            animate="visible"
            variants={fadeUp}
            className="body-lead mt-6"
            style={{ color: 'var(--color-on-dark)' }}
          >
            x402 outward payments — normalized, held to a spend limit before signing, posted as
            double-entry journals, exported for accounting, reconciled monthly. One command, over a
            sample ledger.
          </motion.p>

          <motion.div
            custom={2}
            initial="hidden"
            animate="visible"
            variants={fadeUp}
            className="mt-9"
          >
            <CtaButton href={REPO_URL} />
            <p
              className="mt-4 text-[0.8rem]"
              style={{ color: 'var(--color-on-dark)', opacity: 0.62 }}
            >
              Runs on bundled sample data. Not a live integration.
            </p>
          </motion.div>
        </div>

        {/* What the repo actually is, at the foot of the hero. */}
        <motion.div
          custom={3}
          initial="hidden"
          animate="visible"
          variants={fadeUp}
          className="mt-auto"
          style={{ borderTop: '1px solid rgba(242,242,238,0.14)' }}
        >
          <ul
            className="shell flex flex-wrap items-center gap-x-3 gap-y-2 px-5 sm:px-8 py-5 text-[0.68rem] font-semibold tracking-[0.13em]"
            style={{ color: 'var(--color-on-dark)' }}
          >
            {FACTS.map((f, i) => (
              <li key={f} className="flex items-center gap-3">
                <span style={{ opacity: 0.62 }}>{f.toUpperCase()}</span>
                {i < FACTS.length - 1 && (
                  <span aria-hidden="true" style={{ opacity: 0.28 }}>
                    ·
                  </span>
                )}
              </li>
            ))}
          </ul>
        </motion.div>
      </div>
    </section>
  )
}
