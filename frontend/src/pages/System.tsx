import { ConnectionPanel } from '../components/ConnectionPanel'
import { environmentLabel } from '../services/api'

export default function System() {
  return (
    <>
      <header className="page-heading">
        <div>
          <span className="eyebrow">OPERATIONS</span>
          <h1>
            System status<span className="heading-dot">.</span>
          </h1>
        </div>
        <span className="outline-label">{environmentLabel}</span>
      </header>
      <ConnectionPanel expanded />
    </>
  )
}
