import { useEffect, useState } from 'react'
import { api, type SavedWatch } from './api'
import { ErrorBox, StatusBadge, When } from './ui'

export default function WatchList() {
  const [watches, setWatches] = useState<SavedWatch[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.watches().then(setWatches, (e: Error) => setError(e.message))
  }, [])

  return (
    <section>
      <div className="page-head">
        <h1>Watches</h1>
        <a className="button" href="#/new">
          New watch
        </a>
      </div>
      {error && <ErrorBox message={error} />}
      {watches === null && !error && <p className="muted">Loading…</p>}
      {watches?.length === 0 && (
        <div className="card empty">
          <p>No saved watches yet.</p>
          <p className="muted">
            A watch checks a source, pulls records out of it, and acts when a condition is met.
            Write one, try it against the live source, then save it.
          </p>
        </div>
      )}
      {watches && watches.length > 0 && (
        <div className="table-scroll">
          <table className="watch-table">
            <thead>
              <tr>
                <th>Watch</th>
                <th>Last run</th>
                <th className="num">Events</th>
              </tr>
            </thead>
            <tbody>
              {watches.map((w) => (
                <tr key={w.name}>
                  <td>
                    <a href={`#/watch/${encodeURIComponent(w.name)}`}>{w.name}</a>
                  </td>
                  <td>
                    {w.last_run ? (
                      <span className="last-run" title={w.last_run.detail}>
                        <When iso={w.last_run.started_at} />
                        <StatusBadge status={w.last_run.status} />
                      </span>
                    ) : (
                      <span className="muted">never</span>
                    )}
                  </td>
                  <td className="num">{w.events}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
