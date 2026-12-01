// The dashboard: three pages chosen by the URL's hash, so the server only ever serves one
// index.html and a reload or a bookmark lands on the same page.
//
//   #/              the watches, with each one's last run
//   #/new           write a watch, try it, save it
//   #/watch/<name>  edit a saved watch; its runs and events
//   #/events        every event, newest first

import { useEffect, useState } from 'react'
import { setToken, UNAUTHORIZED } from './api'
import EventsPage from './EventsPage'
import WatchEditor from './WatchEditor'
import WatchList from './WatchList'

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const onChange = () => setHash(window.location.hash)
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return hash
}

function TokenForm() {
  const [value, setValue] = useState('')
  return (
    <form
      className="card token-form"
      onSubmit={(e) => {
        e.preventDefault()
        setToken(value.trim())
        window.location.reload()
      }}
    >
      <h2>Access token</h2>
      <p>This server needs its token (MONIVAHTI_TOKEN). It's kept in this browser only.</p>
      <input
        type="password"
        aria-label="Access token"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        autoFocus
      />
      <button type="submit">Continue</button>
    </form>
  )
}

export default function App() {
  const hash = useHash()
  const [locked, setLocked] = useState(false)
  useEffect(() => {
    const lock = () => setLocked(true)
    window.addEventListener(UNAUTHORIZED, lock)
    return () => window.removeEventListener(UNAUTHORIZED, lock)
  }, [])

  const path = hash.replace(/^#/, '') || '/'
  let page
  let section: 'watches' | 'events' = 'watches'
  if (path === '/new') {
    page = <WatchEditor key="new" name={null} />
  } else if (path.startsWith('/watch/')) {
    const name = decodeURIComponent(path.slice('/watch/'.length))
    page = <WatchEditor key={name} name={name} />
  } else if (path === '/events') {
    page = <EventsPage />
    section = 'events'
  } else {
    page = <WatchList />
  }

  return (
    <>
      <header className="top">
        <a href="#/" className="brand">
          Monivahti
        </a>
        <nav>
          <a href="#/" aria-current={section === 'watches' ? 'page' : undefined}>
            Watches
          </a>
          <a href="#/events" aria-current={section === 'events' ? 'page' : undefined}>
            Events
          </a>
        </nav>
      </header>
      <main>{locked ? <TokenForm /> : page}</main>
    </>
  )
}
