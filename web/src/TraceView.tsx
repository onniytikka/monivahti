// What "Try it" found, one card per stage, so a broken watch shows *where* it broke: a wrong
// URL fails at the source, a wrong field path at extract, a wrong threshold at condition.

import type { ReactNode } from 'react'
import type { Trace } from './api'
import { RecordInline, RecordTable } from './ui'

type StageName = 'source' | 'extract' | 'condition'
const ORDER: StageName[] = ['source', 'extract', 'condition']

function stageState(trace: Trace, stage: StageName): 'done' | 'failed' | 'skipped' {
  if (trace.status === 'ok' || trace.stage === null) return 'done'
  const stopped = ORDER.indexOf(trace.stage)
  const here = ORDER.indexOf(stage)
  return here < stopped ? 'done' : here === stopped ? 'failed' : 'skipped'
}

function Stage({
  n,
  title,
  state,
  children,
}: {
  n: number
  title: string
  state: 'done' | 'failed' | 'skipped'
  children: ReactNode
}) {
  return (
    <section className={`card stage stage-${state}`} aria-label={title}>
      <h3>
        <span className="stage-n">{n}</span> {title}
        {state === 'skipped' && <span className="muted"> — not reached</span>}
      </h3>
      {state !== 'skipped' && children}
    </section>
  )
}

export default function TraceView({ trace }: { trace: Trace }) {
  const failedHere = (stage: StageName) =>
    stageState(trace, stage) === 'failed' && (
      <p className={trace.status === 'no_data' ? 'note' : 'error-box'} role="alert">
        {trace.status === 'no_data' ? 'No data yet: ' : ''}
        {trace.error}
      </p>
    )
  const matches = trace.checks.filter((c) => c.matched)
  const fresh = matches.filter((c) => !c.seen).length

  return (
    <div className="trace">
      <Stage n={1} title="Source" state={stageState(trace, 'source')}>
        {failedHere('source')}
        {trace.source !== null && <pre className="source">{trace.source}</pre>}
      </Stage>

      <Stage n={2} title="Extract" state={stageState(trace, 'extract')}>
        {failedHere('extract')}
        {trace.stage !== 'extract' &&
          (trace.records.length ? (
            <>
              <p className="muted">
                {trace.records.length} record{trace.records.length === 1 ? '' : 's'}
              </p>
              <RecordTable records={trace.records} />
            </>
          ) : (
            <p className="muted">Nothing to extract.</p>
          ))}
      </Stage>

      <Stage n={3} title="Condition" state={stageState(trace, 'condition')}>
        {failedHere('condition')}
        {trace.checks.length > 0 && (
          <>
            <p className="summary">
              {matches.length} of {trace.checks.length} match
              {matches.length > 0 &&
                ` · a run now would act on ${fresh}` +
                  (fresh < matches.length ? ` (${matches.length - fresh} already seen)` : '')}
            </p>
            <ul className="checks">
              {trace.checks.map((check, i) => (
                <li key={i} className={check.matched ? 'check match' : 'check'}>
                  <span className="check-mark" aria-label={check.matched ? 'match' : 'no match'}>
                    {check.matched ? '✓' : '✗'}
                  </span>
                  <RecordInline record={check.record} />
                  <span className="muted reason">{check.reason}</span>
                  {check.matched && (
                    <span className={check.seen ? 'badge badge-seen' : 'badge badge-new'}>
                      {check.seen ? 'already an event' : 'new'}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </Stage>
    </div>
  )
}
