// Small pieces shared by the pages.

import type { Run } from './api'

const STATUS_TEXT: Record<Run['status'], string> = {
  new: 'new event',
  seen: 'already seen',
  no_match: 'no match',
  unchanged: 'unchanged',
  no_data: 'no data yet',
  skipped: 'not here',
  error: 'error',
}

export function StatusBadge({ status }: { status: Run['status'] }) {
  return <span className={`badge badge-${status}`}>{STATUS_TEXT[status]}</span>
}

/** "2 Dec 14:05" in the viewer's own time zone; the full timestamp on hover. */
export function When({ iso }: { iso: string }) {
  const date = new Date(iso)
  const text = date.toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
  return (
    <time dateTime={iso} title={date.toString()}>
      {text}
    </time>
  )
}

function show(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

/** A record's fields as a table: one column per field, one row per record. */
export function RecordTable({ records }: { records: Record<string, unknown>[] }) {
  // Records from one extractor share their fields, but an optional field can be missing.
  const columns = [...new Set(records.flatMap((r) => Object.keys(r)))]
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {records.map((record, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c}>{show(record[c])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** One record inline: "price 2.5 · hour 1". */
export function RecordInline({ record }: { record: Record<string, unknown> }) {
  return (
    <span className="record">
      {Object.entries(record).map(([key, value]) => (
        <span key={key} className="field">
          <span className="field-name">{key}</span> {show(value)}
        </span>
      ))}
    </span>
  )
}

export function ErrorBox({ message }: { message: string }) {
  return (
    <p className="error-box" role="alert">
      {message}
    </p>
  )
}
