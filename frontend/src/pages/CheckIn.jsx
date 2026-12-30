import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowLeft, ArrowUp, Bot, CalendarCheck, Check, CheckCircle2, ChevronDown, Clock,
  Flag, History, ListChecks, RefreshCw, RotateCcw, Sparkles, Target, Trash2, TrendingUp, UserRound, X,
} from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, json } from '../services/api'
import '../styles/checkin.css'

// The four topics the mentor walks through. Keys match the backend (services/checkin.py TOPICS).
const TOPICS = [
  { key: 'progress', label: 'Progress', hint: 'What you finished', Icon: TrendingUp },
  { key: 'blockers', label: 'Blockers', hint: 'What slowed you down', Icon: AlertTriangle },
  { key: 'effort', label: 'Effort', hint: 'Hours and confidence', Icon: Clock },
  { key: 'nextSteps', label: 'Next steps', hint: 'Plan for next week', Icon: Target },
]
const MAX_LEN = 2000
const HEALTH_TONE = { 'On Track': 'good', Completed: 'good', 'Needs Attention': 'warn', 'At Risk': 'bad' }

const fmtDate = (value) => (value ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '')
const fmtTime = (value) => (value ? new Date(value).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) : '')
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`
const isNone = (text) => !text || /^none$/i.test(String(text).trim())

export default function CheckIn() {
  const { id } = useParams()
  const [project, setProject] = useState(null)
  const [history, setHistory] = useState({ currentWeek: 1, activeCheckInId: null, checkIns: [] })
  const [hasPlan, setHasPlan] = useState(true)
  const [checkIn, setCheckIn] = useState(null)      // the open check-in, or the one that was just finished
  const [input, setInput] = useState('')
  const [pending, setPending] = useState(null)      // the student's message while the mentor is answering
  const [failed, setFailed] = useState(null)        // a message that could not be sent, so it can be retried
  const [health, setHealth] = useState(null)
  const [planAdj, setPlanAdj] = useState(null)      // { recommended, reasons } from the finish response
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [chatError, setChatError] = useState('')
  const [busy, setBusy] = useState('')              // '', 'start', 'send', 'finish', 'discard', 'apply'
  const [loading, setLoading] = useState(true)
  const [confirm, setConfirm] = useState(null)      // { title, text, action, danger, onYes }

  async function load() {
    setLoading(true)
    setError('')
    try {
      const [p, h, m] = await Promise.all([api(`/projects/${id}`), api(`/projects/${id}/checkins`), api(`/projects/${id}/milestones`)])
      setProject(p.project)
      setHistory(h)
      setHasPlan((m.milestones || []).length > 0)
      setCheckIn(h.activeCheckInId ? (await api(`/projects/${id}/checkins/${h.activeCheckInId}`)).checkIn : null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [id])

  async function run(kind, task, onFail) {
    setBusy(kind)
    setError('')
    try { await task() } catch (e) { onFail ? onFail(e) : setError(e.message) } finally { setBusy('') }
  }
  const refreshHistory = () => api(`/projects/${id}/checkins`).then(setHistory).catch(() => {})
  const doneThisWeek = history.checkIns.some((c) => c.week === history.currentWeek)

  function askStart() {
    if (doneThisWeek) {
      setConfirm({
        title: `Week ${history.currentWeek} is already done`,
        text: 'You already saved a check-in for this week. Do you want to start another one anyway?',
        action: 'Start another', onYes: () => start(true),
      })
    } else start(false)
  }

  async function start(force) {
    setNotice('')
    setHealth(null)
    setPlanAdj(null)
    setChatError('')
    setFailed(null)
    await run('start', async () => {
      const r = await api(`/projects/${id}/checkins`, json('POST', force ? { force: true } : {}))
      setCheckIn(r.checkIn)
      refreshHistory()
    }, (e) => {
      setError(e.message)
      // Another tab may have opened a check-in already: reload so the student lands in it.
      if (/in progress/i.test(e.message)) load()
    })
  }

  async function send(text) {
    const message = (text || '').trim()
    if (!message || busy || !checkIn) return
    setInput('')
    setPending(message)
    setFailed(null)
    setChatError('')
    await run('send', async () => {
      const r = await api(`/projects/${id}/checkins/${checkIn.id}/messages`, json('POST', { message, topic: checkIn.activeTopic }))
      setCheckIn(r.checkIn)
    }, (e) => {
      setChatError(e.message)
      setFailed(message)
    })
    setPending(null)
  }

  function askFinish(early) {
    if (!early) return finish(false)
    const missing = TOPICS.filter((t) => !checkIn.coverage?.[t.key]).map((t) => t.label.toLowerCase())
    setConfirm({
      title: 'Finish early?',
      text: `You have not talked about ${missing.join(', ')} yet. Your mentor will save the check-in with what you have shared so far.`,
      action: 'Finish and save', onYes: () => finish(true),
    })
  }

  async function finish(early) {
    setChatError('')
    await run('finish', async () => {
      const r = await api(`/projects/${id}/checkins/${checkIn.id}/finish`, json('POST', { early }))
      setCheckIn(r.checkIn)
      setHealth(r.projectHealth)
      setPlanAdj(r.planAdjustment)
      setFailed(null)
      refreshHistory()
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }, (e) => setChatError(e.message))
  }

  function askDiscard() {
    setConfirm({
      title: 'Discard this check-in?',
      text: 'The conversation will be deleted and nothing will be saved to your progress.',
      action: 'Discard', danger: true,
      onYes: () => run('discard', async () => {
        await api(`/projects/${id}/checkins/${checkIn.id}/cancel`, { method: 'POST' })
        setCheckIn(null)
        setInput('')
        setFailed(null)
        setChatError('')
        refreshHistory()
      }, (e) => setChatError(e.message)),
    })
  }

  async function applySuggestions(orders) {
    await run('apply', async () => {
      const r = await api(`/projects/${id}/checkins/${checkIn.id}/apply-suggestions`, json('POST', { milestoneOrders: orders }))
      setCheckIn(r.checkIn)
      setHealth(r.projectHealth)
      setNotice(r.applied.length
        ? `Updated ${plural(r.applied.length, 'milestone')}. Project is now ${r.projectHealth?.overallProgress ?? 0}% complete.`
        : 'Nothing needed updating.')
    })
  }

  if (loading) {
    return (
      <div className="ci-page">
        <div className="ci-skeleton"><span /><span /><span /></div>
      </div>
    )
  }

  const open = checkIn?.status === 'active'
  const done = checkIn?.status === 'completed'

  return (
    <div className="ci-page">
      <Link to={`/projects/${id}`} className="back-link"><ArrowLeft size={15} /> Back to project</Link>
      {error && (
        <div className="alert alert-error ci-alert">
          <AlertTriangle size={15} /> <span>{error}</span>
          <button onClick={load}>Try again</button>
        </div>
      )}
      {notice && <div className="alert alert-success ci-alert"><CheckCircle2 size={15} /> <span>{notice}</span><button onClick={() => setNotice('')}>Dismiss</button></div>}

      {!checkIn && (
        <>
          <Intro week={history.currentWeek} project={project} hasPlan={hasPlan} projectId={id}
            doneThisWeek={doneThisWeek} busy={busy === 'start'} onStart={askStart} />
          <Stats items={history.checkIns} />
          <PastCheckIns items={history.checkIns} />
        </>
      )}

      {open && (
        <Conversation
          checkIn={checkIn} project={project} input={input} setInput={setInput}
          pending={pending} failed={failed} chatError={chatError} busy={busy}
          onSelectTopic={(topic) => setCheckIn((current) => ({ ...current, activeTopic: topic }))}
          onSend={send} onRetry={() => send(failed)} onDismissError={() => { setChatError(''); setFailed(null) }}
          onFinish={askFinish} onDiscard={askDiscard}
        />
      )}

      {done && (
        <Result checkIn={checkIn} projectId={id} health={health} planAdj={planAdj} busy={busy === 'apply'}
          onApply={applySuggestions} onBack={() => { setCheckIn(null); setNotice(''); refreshHistory() }} />
      )}

      {confirm && <ConfirmDialog {...confirm} onClose={() => setConfirm(null)} />}
    </div>
  )
}

/* ------------------------------------------------------------------ start screen */

function Intro({ week, project, hasPlan, projectId, doneThisWeek, busy, onStart }) {
  return (
    <section className="ci-hero">
      <div className="ci-hero-copy">
        <span className="ci-kicker"><CalendarCheck size={14} /> WEEKLY CHECK-IN</span>
        <h2>Week {week} check-in</h2>
        {project?.title && <p className="ci-hero-project">{project.title}</p>}
        <p className="ci-hero-text">
          A short chat with your mentor about this week. It takes about five minutes, and your answers update your progress and project health.
        </p>
        {hasPlan ? (
          <div className="ci-hero-actions">
            <button className="ci-btn ci-btn-light" onClick={onStart} disabled={busy}>
              {busy ? <><span className="ci-spin" /> Preparing your mentor…</> : <><Sparkles size={16} /> {doneThisWeek ? 'Start another check-in' : 'Start this week’s check-in'}</>}
            </button>
            {doneThisWeek
              ? <span className="ci-hero-note"><CheckCircle2 size={14} /> Week {week} already saved</span>
              : <span className="ci-hero-note"><Clock size={14} /> About 5 minutes</span>}
          </div>
        ) : (
          <div className="ci-hero-warn">
            <AlertTriangle size={16} />
            <span>Generate your project blueprint first so your mentor knows your plan.</span>
            <Link to={`/projects/${projectId}`}>Go to project</Link>
          </div>
        )}
      </div>
      <ol className="ci-hero-steps">
        {TOPICS.map(({ key, label, hint, Icon }, i) => (
          <li key={key}>
            <span className="ci-step-icon"><Icon size={16} /></span>
            <span><b>{i + 1}. {label}</b><small>{hint}</small></span>
          </li>
        ))}
      </ol>
    </section>
  )
}

function Stats({ items }) {
  if (!items.length) return null
  const hours = items.reduce((sum, c) => sum + (Number(c.collected?.hoursSpent) || 0), 0)
  const conf = items.map((c) => c.collected?.confidence).filter((v) => v != null)
  const avg = conf.length ? (conf.reduce((a, b) => a + b, 0) / conf.length).toFixed(1) : '–'
  const last = items[0]
  return (
    <div className="ci-stats">
      <Stat Icon={ListChecks} tone="blue" label="Check-ins saved" value={items.length} />
      <Stat Icon={Clock} tone="green" label="Hours logged" value={Math.round(hours * 10) / 10} />
      <Stat Icon={TrendingUp} tone="orange" label="Average confidence" value={avg === '–' ? avg : `${avg}/5`} />
      <Stat Icon={CalendarCheck} tone="purple" label="Last check-in" value={`Week ${last.week}`} sub={fmtDate(last.completedAt)} />
    </div>
  )
}

function Stat({ Icon, tone, label, value, sub }) {
  return (
    <div className="ci-stat">
      <span className={`ci-stat-icon ${tone}`}><Icon size={17} /></span>
      <div><small>{label}</small><b>{value}</b>{sub && <em>{sub}</em>}</div>
    </div>
  )
}

function PastCheckIns({ items }) {
  if (!items.length) {
    return (
      <section className="ci-card ci-empty">
        <span className="ci-empty-icon"><History size={20} /></span>
        <h3>No check-ins yet</h3>
        <p>Your weekly check-ins will show up here, so you can see how your project moved week by week.</p>
      </section>
    )
  }
  return (
    <section className="ci-card">
      <div className="ci-card-head">
        <div><span className="eyebrow">HISTORY</span><h3>Past check-ins</h3></div>
        <span className="count-badge">{items.length}</span>
      </div>
      <div className="ci-timeline">
        {items.map((item, index) => <HistoryItem key={item.id} item={item} defaultOpen={index === 0} />)}
      </div>
    </section>
  )
}

function HistoryItem({ item, defaultOpen }) {
  const [openItem, setOpenItem] = useState(defaultOpen)
  const s = item.summary || {}
  const c = item.collected || {}
  return (
    <article className={`ci-tl-item ${openItem ? 'open' : ''}`}>
      <span className="ci-tl-dot" />
      <button className="ci-tl-head" onClick={() => setOpenItem((v) => !v)} aria-expanded={openItem}>
        <span className="ci-week-pill">Week {item.week}</span>
        <span className="ci-tl-date">{fmtDate(item.completedAt)}</span>
        <span className="ci-tl-meta">
          {c.hoursSpent != null && <span><Clock size={12} /> {c.hoursSpent} h</span>}
          {c.confidence != null && <Confidence value={c.confidence} />}
          {item.needsPlanReview && <span className="ci-tag warn">Plan review</span>}
        </span>
        <ChevronDown size={16} className="ci-chev" />
      </button>
      {!openItem && s.summary && <p className="ci-tl-preview">{s.summary}</p>}
      {openItem && (
        <div className="ci-tl-body">
          {s.summary && <p>{s.summary}</p>}
          <div className="ci-cols">
            <ListBlock title="Completed" Icon={CheckCircle2} tone="green" items={s.completedTasks} />
            {!isNone(s.challenges) && <ListBlock title="Challenges" Icon={AlertTriangle} tone="orange" items={[s.challenges]} />}
            <ListBlock title="Focus for next week" Icon={Target} tone="blue" items={s.nextWeekFocus} />
          </div>
          {s.mentorFeedback && <div className="ci-feedback small"><Sparkles size={15} /><p><b>Mentor feedback</b>{s.mentorFeedback}</p></div>}
        </div>
      )}
    </article>
  )
}

function Confidence({ value }) {
  return (
    <span className="ci-conf" title={`Confidence ${value}/5`}>
      {[1, 2, 3, 4, 5].map((n) => <i key={n} className={n <= value ? 'on' : ''} />)}
    </span>
  )
}

/* ------------------------------------------------------------------ live conversation */

function Conversation({ checkIn, project, input, setInput, pending, failed, chatError, busy, onSend, onRetry, onDismissError, onFinish, onDiscard, onSelectTopic }) {
  const stream = useRef(null)
  const box = useRef(null)
  const coverage = checkIn.coverage || {}
  const covered = TOPICS.filter((t) => coverage[t.key]).length
  const limitHit = checkIn.studentTurns >= checkIn.maxStudentTurns
  const replying = busy === 'send'
  const locked = !!busy
  const current = TOPICS.find((t) => t.key === checkIn.activeTopic && !coverage[t.key]) || TOPICS.find((t) => !coverage[t.key])

  // Keep the newest message in view (scroll only the chat box, not the whole page).
  useLayoutEffect(() => {
    const el = stream.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [checkIn.messages.length, pending, replying, chatError])

  // Grow the textarea with its content, up to the CSS max height.
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`
  }, [input])

  // Put the cursor back in the box when the mentor has answered.
  useEffect(() => { if (!busy && !limitHit) box.current?.focus() }, [busy, checkIn.messages.length, limitHit])

  const submit = (e) => { e.preventDefault(); onSend(input) }

  return (
    <div className="ci-chat-layout">
      <section className="ci-chat">
        <header className="ci-chat-head">
          <div className="ci-bot-avatar"><Bot size={20} /></div>
          <div className="ci-chat-title">
            <h2>Week {checkIn.week} check-in</h2>
            <p><span className="status-dot" /> Project mentor{project?.title ? ` · ${project.title}` : ''}</p>
          </div>
          <button className="ci-icon-btn" onClick={onDiscard} disabled={locked} title="Discard check-in" aria-label="Discard check-in"><Trash2 size={16} /></button>
        </header>

        <div className="ci-topic-bar" aria-label="Check-in topics">
          {TOPICS.map(({ key, label, Icon }) => {
            const state = coverage[key] ? 'done' : current?.key === key ? 'now' : ''
            return (
              <button key={key} type="button" className={`ci-topic ${state}`} disabled={locked || coverage[key]} onClick={() => onSelectTopic(key)} aria-current={current?.key === key ? 'step' : undefined} title={coverage[key] ? 'This topic is already covered' : `Talk about ${label.toLowerCase()} now`}>
                <span className="ci-topic-icon">{coverage[key] ? <Check size={12} /> : <Icon size={12} />}</span>{label}
              </button>
            )
          })}
          <span className="ci-topic-progress"><i style={{ width: `${(covered / TOPICS.length) * 100}%` }} /></span>
        </div>

        <div className="ci-stream" ref={stream} aria-live="polite">
          {checkIn.messages.map((m, i) => <Bubble key={i} role={m.role} text={m.content} time={m.createdAt} />)}
          {pending && <Bubble role="user" text={pending} sending />}
          {!pending && failed && <Bubble role="user" text={failed} notSent />}
          {replying && (
            <div className="ci-msg from-ai">
              <div className="ci-msg-avatar"><Bot size={15} /></div>
              <div className="ci-typing"><span /><span /><span /></div>
            </div>
          )}
          {chatError && (
            <div className="ci-chat-error" role="alert">
              <AlertTriangle size={15} />
              <span>{chatError}</span>
              {failed && <button onClick={onRetry} disabled={locked}><RotateCcw size={13} /> Retry</button>}
              <button className="ci-x" onClick={onDismissError} aria-label="Dismiss"><X size={14} /></button>
            </div>
          )}
        </div>

        {busy === 'finish' && (
          <div className="ci-saving"><span className="ci-spin dark" /> Saving your check-in and writing your summary…</div>
        )}

        {!locked && !checkIn.ready && checkIn.suggestedReplies?.length > 0 && (
          <div className="ci-chips" aria-label="Quick replies">
            {checkIn.suggestedReplies.map((r) => <button key={r} onClick={() => onSend(r)}>{r}</button>)}
          </div>
        )}

        {checkIn.ready && busy !== 'finish' && (
          <div className="ci-ready">
            <CheckCircle2 size={18} />
            <span><b>All set!</b> Your mentor has everything needed. Add more if you like, or save now.</span>
            <button className="ci-btn ci-btn-primary" onClick={() => onFinish(false)} disabled={locked}><Check size={15} /> Finish and save</button>
          </div>
        )}

        <form className="ci-composer" onSubmit={submit}>
          <div className={`ci-input ${limitHit ? 'disabled' : ''}`}>
            <textarea ref={box} value={input} rows="1" maxLength={MAX_LEN}
              onChange={(e) => setInput(e.target.value)}
              disabled={locked || limitHit}
              placeholder={limitHit ? 'Message limit reached. Please finish the check-in to save it.' : current ? `Reply about ${current.label.toLowerCase()}…` : 'Add anything else…'}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); onSend(input) } }} />
            <button type="submit" disabled={locked || limitHit || !input.trim()} aria-label="Send message"><ArrowUp size={18} /></button>
          </div>
          <div className="ci-composer-foot">
            <small>Enter to send · Shift + Enter for a new line</small>
            {input.length > MAX_LEN * 0.8 && <small className={input.length >= MAX_LEN ? 'over' : ''}>{input.length}/{MAX_LEN}</small>}
          </div>
        </form>
      </section>

      <aside className="ci-side">
        <div className="ci-card ci-side-card">
          <span className="eyebrow">THIS CHECK-IN</span>
          <ul className="ci-checklist">
            {TOPICS.map(({ key, label, hint, Icon }) => (
              <li key={key} className={coverage[key] ? 'done' : current?.key === key ? 'now' : ''}>
                <button type="button" onClick={() => onSelectTopic(key)} disabled={locked || coverage[key]} aria-current={current?.key === key ? 'step' : undefined} title={coverage[key] ? 'This topic is already covered' : `Select ${label.toLowerCase()}`}>
                  <span className="ci-check-icon">{coverage[key] ? <Check size={13} /> : <Icon size={13} />}</span>
                  <span><b>{label}</b><small>{coverage[key] ? 'Covered' : current?.key === key ? 'Talking about this now' : hint}</small></span>
                </button>
              </li>
            ))}
          </ul>
          <div className="ci-turns">
            <div><small>Replies used</small><b>{checkIn.studentTurns} / {checkIn.maxStudentTurns}</b></div>
            <span className="ci-meter"><i className={limitHit ? 'full' : ''} style={{ width: `${Math.min(100, (checkIn.studentTurns / checkIn.maxStudentTurns) * 100)}%` }} /></span>
          </div>
          <div className="ci-side-actions">
            {checkIn.ready
              ? <button className="ci-btn ci-btn-primary ci-full" onClick={() => onFinish(false)} disabled={locked}>{busy === 'finish' ? <><span className="ci-spin" /> Saving…</> : <><Check size={15} /> Finish and save</>}</button>
              : <button className="ci-btn ci-btn-soft ci-full" onClick={() => onFinish(true)} disabled={locked || !coverage.progress}
                  title={coverage.progress ? '' : 'Share your progress first'}>{busy === 'finish' ? <><span className="ci-spin dark" /> Saving…</> : <><Flag size={15} /> Finish early</>}</button>}
            {!checkIn.ready && !coverage.progress && <small className="muted">Share your progress first to finish early.</small>}
            <button className="ci-btn ci-btn-ghost ci-full" onClick={onDiscard} disabled={locked}><Trash2 size={14} /> Discard</button>
          </div>
        </div>
        <Noted collected={checkIn.collected || {}} />
      </aside>
    </div>
  )
}

// A live view of what the mentor has picked up from the conversation so far.
function Noted({ collected: c }) {
  const rows = []
  if (c.completedTasks?.length) rows.push(['Completed', c.completedTasks.join(' · ')])
  else if (c.noProgress) rows.push(['Completed', 'Nothing this week'])
  if (c.challenges) rows.push(['Blockers', isNone(c.challenges) ? 'None' : c.challenges])
  if (c.hoursSpent != null) rows.push(['Time spent', `${c.hoursSpent} hours`])
  if (c.confidence != null) rows.push(['Confidence', <Confidence key="c" value={c.confidence} />])
  if (c.nextWeekPlan?.length) rows.push(['Next week', c.nextWeekPlan.join(' · ')])
  return (
    <div className="ci-card ci-side-card">
      <span className="eyebrow">WHAT YOUR MENTOR NOTED</span>
      {rows.length === 0
        ? <p className="ci-noted-empty">Your answers will show up here as you chat.</p>
        : <dl className="ci-noted">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}
    </div>
  )
}

function Bubble({ role, text, time, sending, notSent }) {
  const mine = role === 'user'
  return (
    <div className={`ci-msg ${mine ? 'from-user' : 'from-ai'} ${sending ? 'sending' : ''} ${notSent ? 'not-sent' : ''}`}>
      <div className="ci-msg-avatar">{mine ? <UserRound size={15} /> : <Bot size={15} />}</div>
      <div className="ci-bubble">
        <p>{text}</p>
        <span className="ci-msg-meta">{mine ? 'You' : 'Mentor'}{sending ? ' · sending…' : notSent ? ' · not sent' : time ? ` · ${fmtTime(time)}` : ''}</span>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ result */

function Result({ checkIn, projectId, health, planAdj, busy, onApply, onBack }) {
  const summary = checkIn.summary || {}
  const applied = new Set(checkIn.appliedSuggestions || [])
  const suggestions = summary.milestoneSuggestions || []
  const [selected, setSelected] = useState(() => suggestions.filter((s) => !applied.has(s.milestoneOrder)).map((s) => s.milestoneOrder))
  const picks = selected.filter((o) => !applied.has(o))
  const toggle = (order) => setSelected((cur) => (cur.includes(order) ? cur.filter((x) => x !== order) : [...cur, order]))
  const c = checkIn.collected || {}
  const tone = HEALTH_TONE[health?.health] || 'neutral'
  const showPlanReview = planAdj?.recommended || checkIn.needsPlanReview

  return (
    <div className="ci-result">
      <section className="ci-result-hero">
        <div className="ci-done-mark"><Check size={26} strokeWidth={3} /></div>
        <div>
          <span className="ci-kicker dark">WEEK {checkIn.week} · SAVED</span>
          <h2>Check-in complete</h2>
          <p>Nice work. Your progress has been updated.</p>
        </div>
      </section>

      <div className="ci-stats">
        <Stat Icon={Clock} tone="green" label="Time spent" value={c.hoursSpent != null ? `${c.hoursSpent} h` : '–'} />
        <div className="ci-stat">
          <span className="ci-stat-icon orange"><TrendingUp size={17} /></span>
          <div><small>Confidence</small>{c.confidence != null ? <b className="ci-stat-conf"><Confidence value={c.confidence} /> {c.confidence}/5</b> : <b>–</b>}</div>
        </div>
        {health && <Stat Icon={ListChecks} tone="blue" label="Overall progress" value={`${health.overallProgress}%`} />}
        {health && (
          <div className="ci-stat">
            <span className={`ci-stat-icon health-${tone}`}><CheckCircle2 size={17} /></span>
            <div><small>Project health</small><b className={`ci-health ${tone}`}>{health.health}</b></div>
          </div>
        )}
      </div>

      <section className="ci-card">
        <div className="ci-card-head"><div><span className="eyebrow">SUMMARY</span><h3>This week at a glance</h3></div></div>
        {summary.summary && <p className="ci-summary">{summary.summary}</p>}
        <div className="ci-cols">
          <ListBlock title="Completed" Icon={CheckCircle2} tone="green" items={summary.completedTasks} empty="No completed tasks reported" />
          <ListBlock title="Challenges" Icon={AlertTriangle} tone="orange" items={isNone(summary.challenges) ? [] : [summary.challenges]} empty="No blockers this week" />
          <ListBlock title="Focus for next week" Icon={Target} tone="blue" items={summary.nextWeekFocus} empty="Nothing planned yet" />
        </div>
        {summary.mentorFeedback && <div className="ci-feedback"><Sparkles size={18} /><p><b>Mentor feedback</b>{summary.mentorFeedback}</p></div>}
      </section>

      {suggestions.length > 0 && (
        <section className="ci-card">
          <div className="ci-card-head">
            <div><span className="eyebrow">SUGGESTED MILESTONE UPDATES</span><h3>Update your plan?</h3></div>
          </div>
          <p className="muted ci-note">Based on what you told your mentor. Nothing changes until you confirm.</p>
          <div className="ci-suggestions">
            {suggestions.map((s) => {
              const isApplied = applied.has(s.milestoneOrder)
              const on = isApplied || selected.includes(s.milestoneOrder)
              return (
                <label className={`ci-sugg ${on ? 'on' : ''} ${isApplied ? 'applied' : ''}`} key={s.milestoneOrder}>
                  <input type="checkbox" disabled={isApplied || busy} checked={on} onChange={() => toggle(s.milestoneOrder)} />
                  <span className="ci-sugg-box">{on && <Check size={13} strokeWidth={3} />}</span>
                  <span className="ci-sugg-body">
                    <span className="ci-sugg-top">
                      <b>{s.title}</b>
                      {isApplied ? <span className="ci-tag good">Applied</span> : <span className="ci-sugg-pct">{s.currentProgress}% → <b>{s.suggestedProgress}%</b></span>}
                    </span>
                    <span className="ci-sugg-bar">
                      <i className="now" style={{ width: `${Math.min(s.currentProgress, s.suggestedProgress)}%` }} />
                      <i className={s.suggestedProgress >= s.currentProgress ? 'up' : 'down'} style={{ width: `${Math.abs(s.suggestedProgress - s.currentProgress)}%` }} />
                    </span>
                    <small>{s.reason}</small>
                  </span>
                </label>
              )
            })}
          </div>
          <button className="ci-btn ci-btn-primary" disabled={busy || picks.length === 0} onClick={() => onApply(picks)}>
            {busy ? <><span className="ci-spin" /> Applying…</> : picks.length ? `Apply ${plural(picks.length, 'update')}` : 'All updates applied'}
          </button>
        </section>
      )}

      {showPlanReview && (
        <div className="ci-plan-review">
          <RefreshCw size={18} />
          <div><b>Your plan may need adjusting</b><p>{planAdj?.reasons?.[0] || 'Your mentor thinks the rest of your plan may need a change.'}</p></div>
          <Link className="ci-btn ci-btn-warn" to={`/projects/${projectId}/progress?adjust=1`}>Review plan</Link>
        </div>
      )}

      <div className="ci-result-actions">
        <Link className="ci-btn ci-btn-primary" to={`/projects/${projectId}/progress`}><TrendingUp size={15} /> View progress roadmap</Link>
        <button className="ci-btn ci-btn-soft" onClick={onBack}><History size={15} /> See past check-ins</button>
      </div>
    </div>
  )
}

function ListBlock({ title, Icon, tone, items = [], empty }) {
  const list = (items || []).filter(Boolean)
  if (!list.length && !empty) return null
  return (
    <div className={`ci-list ${tone}`}>
      <h4><Icon size={14} /> {title}</h4>
      {list.length ? <ul>{list.map((x, i) => <li key={i}>{x}</li>)}</ul> : <p className="muted">{empty}</p>}
    </div>
  )
}

/* ------------------------------------------------------------------ confirm dialog */

function ConfirmDialog({ title, text, action, danger, onYes, onClose }) {
  const yes = useRef(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    yes.current?.focus()
    const onKey = (e) => { if (e.key === 'Escape') close.current() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <div className="ci-modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="ci-modal" role="dialog" aria-modal="true" aria-labelledby="ci-modal-title">
        <span className={`ci-modal-icon ${danger ? 'danger' : ''}`}>{danger ? <Trash2 size={18} /> : <AlertTriangle size={18} />}</span>
        <h3 id="ci-modal-title">{title}</h3>
        <p>{text}</p>
        <div className="ci-modal-actions">
          <button className="ci-btn ci-btn-soft" onClick={onClose}>Cancel</button>
          <button ref={yes} className={`ci-btn ${danger ? 'ci-btn-danger' : 'ci-btn-primary'}`} onClick={() => { onClose(); onYes() }}>{action}</button>
        </div>
      </div>
    </div>
  )
}
