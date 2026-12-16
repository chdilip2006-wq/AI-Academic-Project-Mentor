import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, CalendarCheck, Check, Clock3, MessageCircle, Sparkles, TriangleAlert } from 'lucide-react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api, json } from '../services/api'
import '../styles/progress.css'

// Plain-language labels. Each state also has an icon, so meaning never depends on colour alone.
const STATE = {
  done: { label: 'Done', icon: <Check size={13} /> },
  behind: { label: 'Behind plan', icon: <TriangleAlert size={13} /> },
  current: { label: 'This week', icon: <Clock3 size={13} /> },
  upcoming: { label: 'Coming up', icon: null },
}
const fmtDate = (value) => (value ? new Date(value).toLocaleDateString() : '')
const HEALTH_BADGE = { 'On Track': 'badge-green', Completed: 'badge-green', 'Needs Attention': 'badge-orange', 'At Risk': 'badge-red' }

export default function Progress() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const [ov, setOv] = useState(null)                 // overview from GET /progress-overview
  const [suggestion, setSuggestion] = useState(null) // the plan-adjustment proposal being reviewed
  const [picked, setPicked] = useState([])           // milestone numbers the student chose to apply
  const [busy, setBusy] = useState('')               // '', 'suggest' or 'apply' (plan review actions)
  const [saving, setSaving] = useState({})           // milestone id -> number of saves still running
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const autoRan = useRef(false)
  const panel = useRef(null)
  const ovRef = useRef(null)                          // latest overview, so quick clicks never work on stale data
  const queues = useRef({})                           // milestone id -> promise chain, so saves reach the server in order
  ovRef.current = ov

  async function load() {
    try {
      const r = await api(`/projects/${id}/progress-overview`)
      ovRef.current = r.overview
      setOv(r.overview)
      return r.overview
    } catch (e) {
      setError(e.message)
      return null
    } finally {
      setLoading(false)
    }
  }

  function review(proposal, suggestionId) {
    setSuggestion({ ...proposal, id: suggestionId })
    setPicked((proposal.proposedChanges || []).map((c) => c.milestoneOrder))
  }

  async function suggest() {
    setBusy('suggest')
    setError('')
    setNotice('')
    try {
      const r = await api(`/projects/${id}/plan-adjustments`, { method: 'POST' })
      review(r.suggestion, r.suggestion.id)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  useEffect(() => {
    load().then((o) => {
      if (!o) return
      if (o.pendingSuggestion) review(o.pendingSuggestion.suggestion, o.pendingSuggestion.id)
      else if (params.get('adjust') === '1' && !autoRan.current) { autoRan.current = true; suggest() }   // arrived from "Review plan"
    })
  }, [id])
  useEffect(() => { if (suggestion) panel.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [suggestion?.id])

  async function apply() {
    setBusy('apply')
    setError('')
    try {
      const r = await api(`/projects/${id}/plan-adjustments/${suggestion.id}/apply`, json('POST', { confirm: true, milestoneOrders: picked }))
      setSuggestion(null)
      setNotice(r.appliedMilestones.length ? `Your plan was updated (${r.appliedMilestones.length} milestone${r.appliedMilestones.length === 1 ? '' : 's'} changed).` : 'No changes were needed.')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  // Saves one milestone change. Saves for the same milestone run one after another; other milestones stay usable.
  function save(milestoneId, patch, message) {
    setError('')
    setSaving((s) => ({ ...s, [milestoneId]: (s[milestoneId] || 0) + 1 }))
    const run = (queues.current[milestoneId] || Promise.resolve()).then(async () => {
      try {
        await api(`/projects/${id}/milestones/${milestoneId}`, json('PATCH', patch))
        setNotice(message || '')
      } catch (e) {
        setError(e.message)
      }
    })
    queues.current[milestoneId] = run
    run.then(async () => {
      setSaving((s) => { const left = (s[milestoneId] || 1) - 1; const next = { ...s }; if (left > 0) next[milestoneId] = left; else delete next[milestoneId]; return next })
      if (queues.current[milestoneId] === run) { delete queues.current[milestoneId]; await load() }   // refresh once the last save lands
    })
  }

  function toggleTask(milestoneId, index) {
    const milestone = ovRef.current.milestones.find((m) => m.id === milestoneId)
    if (!milestone) return
    const tasks = milestone.tasks.map((t, i) => (i === index ? { ...t, done: !t.done } : t))
    const done = tasks.filter((t) => t.done).map((t) => t.text)
    const progress = tasks.length ? Math.round((100 * done.length) / tasks.length) : 0
    const state = progress === 100 ? 'done' : milestone.state === 'done' ? 'current' : milestone.state
    const status = progress === 100 ? 'Completed' : milestone.status === 'Completed' ? 'In Progress' : milestone.status
    // Optimistic update: the tick shows at once; the server works out the percentage and status from the ticked tasks.
    const next = { ...ovRef.current, milestones: ovRef.current.milestones.map((m) => (m.id === milestoneId ? { ...m, tasks, progress, state, status } : m)) }
    ovRef.current = next
    setOv(next)
    save(milestoneId, { completedTasks: done }, progress === 100 ? `“${milestone.title}” completed. Well done!` : milestone.state === 'done' ? `“${milestone.title}” reopened.` : '')
  }

  async function dismiss() {
    const current = suggestion
    setSuggestion(null)
    if (!current?.id) return
    try { await api(`/projects/${id}/plan-adjustments/${current.id}/dismiss`, { method: 'POST' }) } catch { /* closing the panel is enough */ }
  }

  if (loading) return <div className="loading-card">Opening your roadmap…</div>
  if (!ov) return <div className="alert alert-error">{error || 'Could not load your progress.'}</div>
  const toggle = (order) => setPicked((cur) => (cur.includes(order) ? cur.filter((o) => o !== order) : [...cur, order]))

  return (
    <div className="page-stack rm-page">
      <Link to={`/projects/${id}`} className="back-link"><ArrowLeft size={15} /> Back to project</Link>
      <div aria-live="polite">
        {error && <div className="alert alert-error" role="alert">{error}</div>}
        {notice && <div className="alert alert-success">{notice}<button onClick={() => setNotice('')}>Dismiss</button></div>}
      </div>

      <section className="rm-hero">
        <div>
          <span className="eyebrow">PROGRESS ROADMAP</span>
          <h2>Week {ov.week} of {ov.plannedWeeks}</h2>
          <span className={`badge rm-health ${HEALTH_BADGE[ov.health] || 'badge-orange'}`}>{ov.health}</span>
        </div>
        <div className="rm-pace">
          <PaceRow label="Your progress" value={ov.overallProgress} />
          <PaceRow label="Planned pace" value={ov.expectedProgress} planned />
        </div>
        <div className="rm-hero-actions">
          <Link className="button button-primary" to={`/projects/${id}/check-in`}><CalendarCheck size={15} /> Weekly check-in</Link>
          <Link className="button button-secondary" to={`/projects/${id}/mentor`}><MessageCircle size={15} /> Ask mentor</Link>
        </div>
      </section>

      {ov.adjustmentRecommended ? (
        <section className="rm-banner warn" role="status">
          <TriangleAlert size={20} />
          <div>
            <h3>Your plan may need a tune-up</h3>
            <ul>{ov.signals.map((s) => <li key={s.code}>{s.message}</li>)}</ul>
            <small>Your mentor can suggest a more realistic plan. You choose what to accept.</small>
          </div>
          <button className="button button-primary" onClick={suggest} disabled={!!busy}>{busy === 'suggest' ? <><span className="spinner" /> Reviewing…</> : <><Sparkles size={15} /> Adjust my plan</>}</button>
        </section>
      ) : (
        <section className="rm-banner ok">
          <Check size={20} />
          <p>You are on pace. Keep ticking off tasks as you finish them.</p>
          <button className="text-link link-button" onClick={suggest} disabled={!!busy}>{busy === 'suggest' ? 'Reviewing…' : 'Ask for a plan review anyway'}</button>
        </section>
      )}

      {suggestion && (
        <section className="rm-review" ref={panel} aria-label="Suggested plan changes">
          <span className="eyebrow">SUGGESTED CHANGES</span>
          <h3>{suggestion.summary}</h3>
          {(suggestion.proposedChanges || []).length === 0
            ? <p className="muted">Your plan already looks realistic. No changes suggested.</p>
            : <p className="muted small">Tick the changes you want. Nothing is changed until you press Apply, and finished work is never touched.</p>}
          {(suggestion.proposedChanges || []).map((c) => (
            <label className="rm-change" key={c.milestoneOrder}>
              <input type="checkbox" checked={picked.includes(c.milestoneOrder)} onChange={() => toggle(c.milestoneOrder)} />
              <div>
                <b>{c.title}</b>
                {c.suggestedWeek != null && <span className="rm-move">Week {c.currentWeek} → Week {c.suggestedWeek}</span>}
                <p>{c.reason}</p>
                <Diff label="Tasks" before={c.currentTasks} after={c.suggestedTasks} />
                <Diff label="Deliverables" before={c.currentDeliverables} after={c.revisedDeliverables} />
              </div>
            </label>
          ))}
          {suggestion.tradeoffs?.length > 0 && <p className="tradeoffs"><b>Trade-offs:</b> {suggestion.tradeoffs.join(' · ')}</p>}
          <div className="rm-review-actions">
            {(suggestion.proposedChanges || []).length > 0 && <button className="button button-primary" onClick={apply} disabled={!!busy || picked.length === 0}>{busy === 'apply' ? 'Applying…' : `Apply ${picked.length} change${picked.length === 1 ? '' : 's'}`}</button>}
            <button className="button button-secondary" onClick={dismiss} disabled={!!busy}>{(suggestion.proposedChanges || []).length ? 'Not now' : 'Close'}</button>
          </div>
        </section>
      )}

      <section>
        <div className="section-heading"><div><span className="eyebrow">YOUR PLAN</span><h2>Week-by-week roadmap</h2></div></div>
        {ov.milestones.length === 0 ? <div className="empty-card"><h3>No plan yet</h3><p>Generate your project blueprint first and your roadmap will appear here.</p><Link className="button button-primary" to={`/projects/${id}`}>Go to project</Link></div> : (
          <ol className="rm-list">
            {ov.milestones.map((m) => {
              const doneCount = m.tasks.filter((t) => t.done).length
              const isSaving = !!saving[m.id]
              return (
                <li className={`rm-item ${m.state}`} key={m.id}>
                  <div className="rm-node" aria-hidden="true">{m.state === 'done' ? <Check size={15} /> : m.order}</div>
                  <article className="rm-card">
                    <header>
                      <span className="rm-week">Week {m.week}</span>
                      <h3>{m.title}</h3>
                      {isSaving && <span className="rm-saving" role="status"><span className="spinner" /> Saving…</span>}
                      <span className={`rm-badge ${m.state}`}>{STATE[m.state].icon}{m.status === 'Delayed' && m.state !== 'done' ? 'Marked delayed' : STATE[m.state].label}</span>
                    </header>
                    <div className="rm-bar" role="progressbar" aria-label={`${m.title} progress`} aria-valuemin="0" aria-valuemax="100" aria-valuenow={m.progress}><span style={{ width: `${m.progress}%` }} /></div>
                    <small className="muted">{m.progress}% done · {doneCount} of {m.tasks.length} tasks{m.dueDate ? ` · due ${fmtDate(m.dueDate)}` : ''}</small>
                    {m.tasks.length === 0 && <p className="muted small">No tasks listed for this milestone. Use “Mark milestone done” when it is finished.</p>}
                    <ul className="rm-tasks">
                      {m.tasks.map((t, i) => (
                        <li key={`${i}-${t.text}`}>
                          <label>
                            <input type="checkbox" checked={t.done} disabled={busy === 'apply'} onChange={() => toggleTask(m.id, i)} />
                            <span className={t.done ? 'finished' : ''}>{t.text}</span>
                          </label>
                        </li>
                      ))}
                    </ul>
                    {m.state !== 'done' ? (
                      <div className="rm-actions">
                        <button className="button button-secondary" disabled={isSaving || !!busy} onClick={() => save(m.id, { progress: 100, completedTasks: m.tasks.map((t) => t.text) }, `“${m.title}” completed. Well done!`)}><Check size={14} /> Mark milestone done</button>
                        {m.status === 'Delayed'
                          ? <button className="text-link link-button" disabled={isSaving || !!busy} onClick={() => save(m.id, { status: m.progress > 0 ? 'In Progress' : 'Not Started' }, 'Back on track.')}>Back on track</button>
                          : <button className="text-link link-button" disabled={isSaving || !!busy} onClick={() => save(m.id, { status: 'Delayed' }, 'Marked as delayed. Your mentor can help re-plan.')}>Mark as delayed</button>}
                      </div>
                    ) : <small className="muted">Finished. Untick a task if you need to reopen it.</small>}
                    <details>
                      <summary>Deliverables and how you know it is finished</summary>
                      <Bullets title="Deliverables" items={m.deliverables} />
                      <Bullets title="Finished when" items={m.completionCriteria} />
                    </details>
                  </article>
                </li>
              )
            })}
          </ol>
        )}
      </section>

      {(ov.lastCheckIn || ov.recentUpdates.length > 0) && (
        <section className="form-card">
          <div className="side-card-heading"><div><span className="eyebrow">RECENT ACTIVITY</span><h3>What you reported lately</h3></div></div>
          {ov.lastCheckIn && <p className="rm-last"><b>Week {ov.lastCheckIn.week} check-in:</b> {ov.lastCheckIn.summary}{ov.lastCheckIn.confidence != null ? ` Confidence ${ov.lastCheckIn.confidence}/5.` : ''}</p>}
          {ov.recentUpdates.map((u, i) => <div className="rm-update" key={i}><span className="badge rm-source">{u.source === 'checkin' ? 'Check-in' : 'Update'}{u.week ? ` · week ${u.week}` : ''}</span><span>{u.summary}</span><small className="muted">{fmtDate(u.createdAt)}</small></div>)}
        </section>
      )}
    </div>
  )
}

function PaceRow({ label, value, planned }) {
  return (
    <div className={`rm-pace-row ${planned ? 'planned' : ''}`}>
      <span>{label}</span>
      <div className="progress-track"><span style={{ width: `${value}%` }} /></div>
      <b>{value}%</b>
    </div>
  )
}

// Shows what will change: removed items struck through, added items highlighted.
function Diff({ label, before = [], after = [] }) {
  if (!after?.length) return null
  const removed = before.filter((x) => !after.includes(x))
  const added = after.filter((x) => !before.includes(x))
  return (
    <div className="rm-diff">
      <h4>{label}</h4>
      <ul>
        {removed.map((x) => <li key={`r${x}`} className="removed"><span className="sr-only">Removed: </span>{x}</li>)}
        {after.map((x) => <li key={`a${x}`} className={added.includes(x) ? 'added' : ''}>{added.includes(x) && <span className="sr-only">Added: </span>}{x}</li>)}
      </ul>
    </div>
  )
}

function Bullets({ title, items = [] }) {
  if (!items?.length) return null
  return <div className="bullet-block"><h4>{title}</h4><ul>{items.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
}
