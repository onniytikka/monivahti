import { useEffect, useState } from 'react'
import { api, type Location, type SavedWatch } from './api'
import { ErrorBox, StatusBadge, When } from './ui'

export default function WatchList() {
  const [watches, setWatches] = useState<SavedWatch[] | null>(null)
  const [error, setError] = useState('')
  const [here, setHere] = useState<Location | null | undefined>(undefined)

  useEffect(() => {
    api.watches().then(setWatches, (e: Error) => setError(e.message))
    api.location().then(setHere, () => setHere(undefined))
  }, [])

  return (
    <section>
      <div className="page-head">
        <h1>Watches</h1>
        <a className="button" href="#/new">
          New watch
        </a>
      </div>
      {here !== undefined && (
        <p className="muted location" aria-label="Location">
          {here ? (
            <>
              📍 {here.place}
              {here.country && `, ${here.country}`} · shared <When iso={here.updated_at} />
            </>
          ) : (
            '📍 No location yet: send your location to the Telegram bot, and watches using {lat} and {lon} follow you.'
          )}
        </p>
      )}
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
