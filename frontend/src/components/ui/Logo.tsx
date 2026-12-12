import { motion } from 'motion/react'

interface LogoProps {
  size?: number
  /** Draw the pulse line on mount. */
  animate?: boolean
}

/**
 * The MemberAssist mark: a shield whose centre line is a heartbeat —
 * protection and care in one stroke.
 */
export function LogoMark({ size = 40, animate = true }: LogoProps) {
  return (
    <span
      className="relative inline-flex shrink-0 items-center justify-center"
      style={{ width: size, height: size }}
    >
      <span aria-hidden="true" className="absolute inset-0 rounded-[30%] bg-tide-400/25 blur-md" />
      <svg viewBox="0 0 40 40" width={size} height={size} aria-hidden="true" className="relative">
        <defs>
          <linearGradient id="ma-shield" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#6be3a8" />
            <stop offset="0.55" stopColor="#17b072" />
            <stop offset="1" stopColor="#0b6a45" />
          </linearGradient>
          <linearGradient id="ma-pulse" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#f7f5f0" />
            <stop offset="1" stopColor="#f5e2b5" />
          </linearGradient>
        </defs>
        <rect x="1" y="1" width="38" height="38" rx="12" fill="#141415" />
        <rect
          x="1"
          y="1"
          width="38"
          height="38"
          rx="12"
          fill="none"
          stroke="rgba(107,227,168,0.35)"
        />
        <path
          d="M20 7.5 30.5 11v8.3c0 6.1-4.2 10.6-10.5 12.5-6.3-1.9-10.5-6.4-10.5-12.5V11L20 7.5Z"
          fill="url(#ma-shield)"
          opacity="0.95"
        />
        <motion.path
          d="M11.5 20.5h4.2l1.9-4.3 3.2 8.4 2.3-5.6h5.4"
          fill="none"
          stroke="url(#ma-pulse)"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          initial={animate ? { pathLength: 0, opacity: 0.4 } : false}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 1.4, ease: [0.65, 0, 0.35, 1], delay: 0.2 }}
        />
      </svg>
    </span>
  )
}

export function Wordmark({ subtitle }: { subtitle?: string }) {
  return (
    <div className="leading-tight">
      <p className="display text-[1.05rem] font-bold text-ink-50">
        Member<span className="text-tide-300">Assist</span>
      </p>
      {subtitle && <p className="eyebrow mt-0.5 !text-[0.62rem]">{subtitle}</p>}
    </div>
  )
}
