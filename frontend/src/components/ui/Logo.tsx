import { motion } from 'motion/react'

interface LogoProps {
  size?: number
  /** Draw the monogram and drop in the dot on mount. */
  animate?: boolean
}

/**
 * The MemberAssist "Guardian" mark: a jade shield carrying a lowercase "m"
 * (the member) with a gold dot above it — protection with a person at its centre.
 */
export function LogoMark({ size = 40, animate = true }: LogoProps) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" className="shrink-0">
      <defs>
        <linearGradient id="ma-guardian" x1="0.15" y1="0" x2="0.85" y2="1">
          <stop offset="0" stopColor="#6be3a8" />
          <stop offset="1" stopColor="#0fa27a" />
        </linearGradient>
      </defs>
      <path
        d="M24 43C13.5 37.8 7 30.6 7 21V10.6L24 5l17 5.6V21c0 9.6-6.5 16.8-17 22Z"
        fill="url(#ma-guardian)"
      />
      <path
        d="M24 43C13.5 37.8 7 30.6 7 21V10.6L24 5l17 5.6V21c0 9.6-6.5 16.8-17 22Z"
        fill="none"
        stroke="rgba(255,255,255,0.22)"
        strokeWidth="0.8"
      />
      <motion.path
        d="M15.2 31.5V22.4a4.4 4.4 0 0 1 8.8 0v9.1M24 22.4a4.4 4.4 0 0 1 8.8 0v9.1"
        fill="none"
        stroke="#08291b"
        strokeWidth="3.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        initial={animate ? { pathLength: 0 } : false}
        animate={{ pathLength: 1 }}
        transition={{ duration: 1.1, ease: [0.65, 0, 0.35, 1], delay: 0.15 }}
      />
      <motion.circle
        cx="24"
        cy="13.4"
        r="2.8"
        fill="#e2ad4b"
        initial={animate ? { scale: 0, opacity: 0 } : false}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ type: 'spring', stiffness: 420, damping: 16, delay: 0.9 }}
        style={{ transformOrigin: '24px 13.4px' }}
      />
    </svg>
  )
}

export function Wordmark({ subtitle }: { subtitle?: string }) {
  return (
    <div className="leading-tight">
      <p className="display text-[1.08rem] font-semibold text-ink-50">MemberAssist</p>
      {subtitle && <p className="mt-0.5 text-[0.72rem] font-medium text-ink-400">{subtitle}</p>}
    </div>
  )
}
