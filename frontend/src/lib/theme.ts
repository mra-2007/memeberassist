/**
 * Chart colours for the "Obsidian Jade" theme: jade, vermilion and gold.
 *
 * The three categorical slots pass the lightness, chroma, normal-vision and
 * contrast checks on the dark chart surface (#141415); the gold/vermilion pair
 * sits in the colour-blind floor band, so every chart also has a legend and an
 * exact-values list. Charts never cycle past three: the rest fold into "Other"
 * (warm grey). No blue, navy, purple or pink anywhere in the palette.
 */
export const SERIES = ['#0fa27a', '#d4501c', '#b59318'] as const
export const OTHER = '#5c5850'

/** Status colours are reserved for meaning, never used as "series 5". */
export const STATUS = {
  good: '#a8d94e',
  warn: '#e2ad4b',
  bad: '#f2804e',
} as const

export const AXIS = {
  grid: 'rgba(235, 225, 205, 0.08)',
  tick: { fontSize: 11, fill: '#948e83' },
  cursor: { fill: 'rgba(53, 208, 138, 0.06)' },
  lineCursor: { stroke: 'rgba(107, 227, 168, 0.4)', strokeWidth: 1 },
} as const

export const TOOLTIP_ITEM = { color: '#d6d1c6' } as const

/** Recharts animation timing, shorter when the user prefers reduced motion. */
export function chartMotion(): { isAnimationActive: boolean; animationDuration: number } {
  const reduce =
    typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  return { isAnimationActive: !reduce, animationDuration: 1100 }
}
