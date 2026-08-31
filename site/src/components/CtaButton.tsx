import { motion } from 'framer-motion'
import { ArrowRightCircle } from 'lucide-react'

export function CtaButton({
  href,
  label = 'View on GitHub',
  className = '',
  fullWidth = false,
}: {
  href: string
  label?: string
  className?: string
  fullWidth?: boolean
}) {
  return (
    <motion.a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      whileHover={{ scale: 1.04, filter: 'brightness(1.1)' }}
      whileTap={{ scale: 0.96 }}
      transition={{ duration: 0.18 }}
      className={`inline-flex items-center justify-center gap-2.5 font-semibold text-white ${className}`}
      style={{
        background: 'var(--color-accent)',
        borderRadius: 50,
        padding: '17px 24px',
        fontSize: 'clamp(0.9rem, 2vw, 1rem)',
        boxShadow: '0 4px 24px rgba(115, 66, 226, 0.28)',
        minWidth: fullWidth ? '100%' : 210,
      }}
    >
      {label}
      <ArrowRightCircle size={20} strokeWidth={2} />
    </motion.a>
  )
}
