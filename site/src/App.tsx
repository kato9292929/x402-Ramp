import { MotionConfig } from 'framer-motion'

import { Hero } from './components/Hero'
import { HowItWorks } from './components/HowItWorks'
import { Why } from './components/Why'
import { Status } from './components/Status'
import { Quickstart } from './components/Quickstart'
import { Footer } from './components/Footer'

export default function App() {
  return (
    // reducedMotion="user" lets Framer drop the transforms (but keep the
    // opacity fades) when the OS asks for reduced motion.
    <MotionConfig reducedMotion="user">
      <Hero />
      <main style={{ background: 'var(--color-bg)' }}>
        <HowItWorks />
        <Why />
        <Status />
        <Quickstart />
      </main>
      <Footer />
    </MotionConfig>
  )
}
