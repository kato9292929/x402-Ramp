import type { CSSProperties } from 'react'
import { motion, type Variants } from 'framer-motion'
import { ArrowRightCircle, Fingerprint, LockKeyhole, Zap } from 'lucide-react'
import { Navbar } from './Navbar'

// 背景動画。site/public/hero.mp4 を置けばそれが使われ、無ければ指定の
// CloudFront URL にフォールバックする（<source> は読み込み失敗で次に進む）。
const LOCAL_VIDEO = `${import.meta.env.BASE_URL}hero.mp4`
const REMOTE_VIDEO =
  'https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260518_003132_8b7edcb6-c64d-4a52-a9ca-879942e122ad.mp4'

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 28 },
  visible: (i: number = 0) => ({
    opacity: 1,
    y: 0,
    transition: { delay: i * 0.15, duration: 0.6, ease: [0.22, 1, 0.36, 1] },
  }),
}

const inlineIcon: CSSProperties = {
  display: 'inline-block',
  verticalAlign: 'middle',
  position: 'relative',
  top: -2,
  color: '#192837',
}

export function Hero() {
  return (
    <section
      className="relative w-full min-h-screen"
      style={{ fontFamily: 'var(--font-body)', color: 'var(--color-text)' }}
    >
      <video
        className="absolute inset-0 h-full w-full object-cover"
        autoPlay
        muted
        loop
        playsInline
      >
        <source src={LOCAL_VIDEO} type="video/mp4" />
        <source src={REMOTE_VIDEO} type="video/mp4" />
      </video>

      <div className="relative z-10">
        <Navbar />

        <div
          className="mx-auto w-full max-w-[1280px] px-5 sm:px-8"
          style={{ paddingTop: 'clamp(40px, 8vw, 72px)' }}
        >
          <div style={{ maxWidth: 560 }}>
            <motion.h1
              custom={0}
              initial="hidden"
              animate="visible"
              variants={fadeUp}
              style={{
                fontFamily: 'var(--font-heading)',
                fontSize: 'clamp(1.65rem, 5vw, 3rem)',
                lineHeight: 1.05,
                letterSpacing: '-0.01em',
                color: '#192837',
                marginBottom: 24,
              }}
            >
              <Zap size={24} style={inlineIcon} /> Lock Down Your Passwords{' '}
              <LockKeyhole size={24} style={inlineIcon} /> with Ironclad Security{' '}
              <Fingerprint size={24} style={inlineIcon} />
            </motion.h1>

            <motion.p
              custom={1}
              initial="hidden"
              animate="visible"
              variants={fadeUp}
              style={{
                fontFamily: 'var(--font-body)',
                fontSize: 'clamp(0.9rem, 2.5vw, 1.1rem)',
                lineHeight: 1.65,
                opacity: 0.8,
                maxWidth: 560,
              }}
            >
              Zero stress, total control. VaultShield keeps you covered with unbreakable storage,
              one-tap access, and pro-grade tools for your non-stop world.
            </motion.p>

            <motion.div
              custom={2}
              initial="hidden"
              animate="visible"
              variants={fadeUp}
              style={{ marginTop: 32 }}
            >
              <motion.button
                type="button"
                whileHover={{ scale: 1.04, filter: 'brightness(1.1)' }}
                whileTap={{ scale: 0.96 }}
                transition={{ duration: 0.18 }}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 32,
                  background: '#7342E2',
                  color: '#fff',
                  borderRadius: 50,
                  padding: '17px 24px',
                  fontFamily: 'var(--font-body)',
                  fontWeight: 600,
                  fontSize: 'clamp(0.9rem, 2vw, 1rem)',
                  boxShadow: '0 4px 24px rgba(115,66,226,0.28)',
                  minWidth: 210,
                  border: 'none',
                  cursor: 'pointer',
                }}
              >
                Get It Free
                <ArrowRightCircle size={20} />
              </motion.button>
            </motion.div>
          </div>
        </div>
      </div>
    </section>
  )
}
