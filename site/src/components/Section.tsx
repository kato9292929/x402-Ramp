import type { ReactNode } from 'react'
import { motion } from 'framer-motion'
import { fadeUp } from '../lib'

/** Shared scroll-in wrapper so every section below the hero uses the hero's cadence. */
export function Reveal({
  children,
  index = 0,
  className = '',
}: {
  children: ReactNode
  index?: number
  className?: string
}) {
  return (
    <motion.div
      custom={index}
      variants={fadeUp}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, amount: 0.25 }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

export function Section({
  id,
  eyebrow,
  title,
  children,
  className = '',
}: {
  id?: string
  eyebrow: string
  title: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section id={id} className={`shell px-5 sm:px-8 py-20 sm:py-28 ${className}`}>
      <Reveal>
        <p className="eyebrow">{eyebrow}</p>
        <h2 className="h-section mt-3 max-w-[720px]">{title}</h2>
      </Reveal>
      {children}
    </section>
  )
}
