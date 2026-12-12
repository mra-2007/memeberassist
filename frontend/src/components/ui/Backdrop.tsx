/** Fixed ambient background behind every screen. Purely decorative. */
export default function Backdrop({ variant }: { variant: 'customer' | 'console' }) {
  if (variant === 'customer') {
    return <div className="backdrop-ivory" aria-hidden="true" />
  }

  return (
    <div className="backdrop-aurora" aria-hidden="true">
      <div className="pool pool-a" />
      <div className="pool pool-b" />
      <div className="pool pool-c" />
      <div className="grid" />
      <div className="grain" />
    </div>
  )
}
