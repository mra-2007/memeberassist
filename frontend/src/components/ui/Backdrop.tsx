/** Fixed ambient background shared by every screen. Purely decorative. */
export default function Backdrop() {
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
