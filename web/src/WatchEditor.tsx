// Write a watch in TOML, try it against the live source, save it. With `name`, edits that
// saved watch and shows its recent runs and events below.

import { useEffect, useState } from 'react'
import { api, type Run, type Trace } from './api'
import { EventList } from './EventsPage'
import TraceView from './TraceView'
import { ErrorBox, StatusBadge, When } from './ui'

export const TEMPLATE = `name = "flask-release"
# Where to look: http_json, web_page or feed
source = { type = "http_json", url = "https://api.github.com/repos/pallets/flask/releases/latest" }
# What to pull out: field paths (or type = "llm" with a schema)
extract = { type = "fields", fields = { tag = "tag_name", published = "published_at" } }
# When to act: always (each new record) or compare
condition = { type = "always" }
actions = [{ type = "log" }]
`

function Runs({ watch }: { watch: string }) {
  const [runs, setRuns] = useState<Run[] | null>(null)
  useEffect(() => {
    api.runs(watch).then(setRuns, () => setRuns([]))
  }, [watch])
  if (runs === null) return <p className="muted">Loading…</p>
  if (runs.length === 0) return <p className="muted">Not run yet. Scheduled runs show up here.</p>
  return (
    <ul className="runs">
      {runs.map((r) => (
        <li key={r.id}>
          <When iso={r.started_at} /> <StatusBadge status={r.status} />{' '}
          <span className="muted">{r.detail}</span>
        </li>
      ))}
    </ul>
  )
}

export default function WatchEditor({ name }: { name: string | null }) {
  const [toml, setToml] = useState(name === null ? TEMPLATE : '')
  const [loaded, setLoaded] = useState(name === null)
  const [trace, setTrace] = useState<Trace | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<'' | 'try' | 'save' | 'delete'>('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    if (name === null) return
    api.watch(name).then(
      (w) => {
        setToml(w.toml)
        setLoaded(true)
      },
      (e: Error) => setError(e.message),
    )
  }, [name])

  // Every action clears the previous outcome first, so what's on screen is always the latest.
  async function act(kind: 'try' | 'save' | 'delete', work: () => Promise<void>) {
    setBusy(kind)
    setError('')
    setNotice('')
    try {
      await work()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }

  const tryIt = () =>
    act('try', async () => {
      setTrace(null)
      setTrace(await api.tryIt(toml))
    })

  const save = () =>
    act('save', async () => {
      const saved = await api.save(toml, name)
      if (saved.name !== name) {
        window.location.hash = `#/watch/${encodeURIComponent(saved.name)}` // new or renamed
      } else {
        setNotice('Saved.')
      }
    })

  const remove = () =>
    act('delete', async () => {
      if (name === null) return
      await api.remove(name)
      window.location.hash = '#/'
    })

  if (!loaded) return error ? <ErrorBox message={error} /> : <p className="muted">Loading…</p>

  return (
    <section>
      <div className="page-head">
        <h1>{name ?? 'New watch'}</h1>
      </div>

      <div className="editor-grid">
        <div className="editor">
          <label htmlFor="toml">Watch (TOML)</label>
          <textarea
            id="toml"
            value={toml}
            spellCheck={false}
            wrap="off"
            onChange={(e) => setToml(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                e.preventDefault()
                tryIt()
              }
            }}
          />
          <div className="actions">
            <button type="button" onClick={tryIt} disabled={busy !== ''}>
              {busy === 'try' ? 'Trying…' : 'Try it'}
            </button>
            <button type="button" className="secondary" onClick={save} disabled={busy !== ''}>
              {busy === 'save' ? 'Saving…' : 'Save'}
            </button>
            {name !== null &&
              (confirmDelete ? (
                <>
                  <button type="button" className="danger" onClick={remove}>
                    Delete {name}
                  </button>
                  <button type="button" className="link" onClick={() => setConfirmDelete(false)}>
                    Keep it
                  </button>
                </>
              ) : (
                <button type="button" className="link" onClick={() => setConfirmDelete(true)}>
                  Delete…
                </button>
              ))}
          </div>
          <p className="muted hint">
            Try it fetches the source now and runs each stage; it stores nothing and sends
            nothing. Ctrl+Enter tries too.
          </p>
          {error && <ErrorBox message={error} />}
          {notice && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}
        </div>

        <div className="result">
          {trace ? (
            <TraceView trace={trace} />
          ) : (
            <div className="card empty muted">
              {busy === 'try' ? 'Fetching…' : 'Press “Try it” to see what each stage produces.'}
            </div>
          )}
        </div>
      </div>

      {name !== null && (
        <div className="history">
          <section>
            <h2>Recent runs</h2>
            <Runs watch={name} />
          </section>
          <section>
            <h2>Events</h2>
            <EventList watch={name} />
          </section>
        </div>
      )}
    </section>
  )
}
