import { useEffect, useState } from 'react'
import { api, type WatchEvent } from './api'
import { ErrorBox, RecordInline, When } from './ui'

/** A list of events; with `watch`, only that watch's (used on the watch's own page too). */
export function EventList({ watch }: { watch?: string }) {
  const [events, setEvents] = useState<WatchEvent[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.events(watch).then(setEvents, (e: Error) => setError(e.message))
  }, [watch])

  if (error) return <ErrorBox message={error} />
  if (events === null) return <p className="muted">Loading…</p>
  if (events.length === 0) return <p className="muted">No events yet.</p>
  return (
    <ul className="events">
      {events.map((e) => (
        <li key={e.id} className="event">
          <div className="event-head">
            <When iso={e.created_at} />
            {!watch && (
              <a href={`#/watch/${encodeURIComponent(e.watch)}`} className="event-watch">
                {e.watch}
              </a>
            )}
          </div>
          <RecordInline record={e.record} />
          <div className="muted reason">{e.reason}</div>
        </li>
      ))}
    </ul>
  )
}

export default function EventsPage() {
  return (
    <section>
      <div className="page-head">
        <h1>Events</h1>
      </div>
      <p className="muted">
        Each record that met its watch's condition, once. The newest 100.
      </p>
      <EventList />
    </section>
  )
}
