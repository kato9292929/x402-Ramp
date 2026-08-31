import type { Variants } from 'framer-motion'

export const REPO_URL = 'https://github.com/kato9292929/x402-Ramp'
export const LICENSE_URL = 'https://github.com/kato9292929/x402-Ramp/blob/main/LICENSE'

/** Heading (0), sub (0.15), CTA (0.30) — the reference cadence. */
export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 28 },
  visible: (i: number = 0) => ({
    opacity: 1,
    y: 0,
    transition: { delay: i * 0.15, duration: 0.6, ease: [0.22, 1, 0.36, 1] },
  }),
}

export const EASE = [0.22, 1, 0.36, 1] as const
