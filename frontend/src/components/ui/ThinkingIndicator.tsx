import { AnimatePresence, motion } from 'motion/react'

/**
 * Shown while an answer is being prepared: the gateway's live stage label,
 * cross-fading as it changes, over a scanning signal bar.
 */
export default function ThinkingIndicator({ stage }: { stage: string }) {
  const label = stage || 'Preparing your answer…'

  return (
    <div role="status" className="min-w-[17rem] sm:min-w-[19rem] py-0.5">
      <div className="flex items-center gap-3">
        <span className="flex items-end gap-[3px]" aria-hidden="true">
          {[0, 1, 2, 3].map((bar) => (
            <motion.span
              key={bar}
              className="w-[3px] rounded-full bg-tide-300"
              animate={{ height: [5, 14, 5] }}
              transition={{ duration: 0.9, repeat: Infinity, delay: bar * 0.12, ease: 'easeInOut' }}
              style={{ height: 5 }}
            />
          ))}
        </span>
        <span className="relative h-5 flex-1 overflow-hidden">
          <AnimatePresence mode="popLayout" initial={false}>
            <motion.span
              key={label}
              initial={{ y: 14, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: -14, opacity: 0 }}
              transition={{ duration: 0.3 }}
              className="absolute inset-0 truncate text-sm text-ink-200"
            >
              {label}
            </motion.span>
          </AnimatePresence>
        </span>
      </div>
      <div
        className="mt-2.5 h-[2px] overflow-hidden rounded-full bg-white/[0.06]"
        aria-hidden="true"
      >
        <div className="h-full w-1/3 animate-scan rounded-full bg-gradient-to-r from-transparent via-tide-300 to-transparent" />
      </div>
    </div>
  )
}
