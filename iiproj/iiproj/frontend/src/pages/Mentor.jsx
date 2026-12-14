import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUp, Bot, CalendarCheck, Map as MapIcon, RotateCcw, Sparkles, Trash2, TriangleAlert, UserRound } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, json } from '../services/api'
import '../styles/mentor.css'

const STATE_LABEL = { behind: 'Behind plan', current: 'This week', upcoming: 'Coming up' }
const timeOf = (value) => (value ? new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '')

// Light formatting for the mentor's answers: paragraphs, "- " bullets, "1. " lists and **bold**. React escapes all text.
function Bold({ text }) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) => (part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : part))
}
function Answer({ text = '' }) {
  const blocks = []
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    const bullet = line.match(/^[-*•]\s+(.*)/)
    const numbered = line.match(/^\d+[.)]\s+(.*)/)
    const last = blocks[blocks.length - 1]
    if (bullet || numbered) {
      const type = bullet ? 'ul' : 'ol'
      if (last?.type === type) last.items.push((bullet || numbered)[1])
      else blocks.push({ type, items: [(bullet || numbered)[1]] })
    } else if (line) {
      if (last?.type === 'p' && !last.closed) last.text += ' ' + line
      else blocks.push({ type: 'p', text: line })
    } else if (last) last.closed = true
  }
  return blocks.map((b, i) => (b.type === 'p'
    ? <p key={i}><Bold text={b.text} /></p>
    : b.type === 'ul'
      ? <ul key={i}>{b.items.map((x, j) => <li key={j}><Bold text={x} /></li>)}</ul>
      : <ol key={i}>{b.items.map((x, j) => <li key={j}><Bold text={x} /></li>)}</ol>))
}

export default function Mentor() {
  const { id } = useParams()
  const [messages, setMessages] = useState([])
  const [project, setProject] = useState(null)
  const [context, setContext] = useState(null)
  const [input, setInput] = useState('')
  const [pending, setPending] = useState('')          // question waiting for an answer
  const [failed, setFailed] = useState('')            // last question that did not get an answer (for Retry)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const end = useRef(null)
  const box = useRef(null)

  useEffect(() => {
    setLoading(true)
    Promise.all([api(`/projects/${id}/chat`), api(`/projects/${id}`)])
      .then(([c, p]) => { setMessages(c.messages || []); setContext(c.context || null); setProject(p.project) })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [id])
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages, pending])
  useEffect(() => {                                    // grow the text box with its content
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [input])

  async function ask(text) {
    const question = (text ?? input).trim()
    if (!question || pending) return
    setInput('')
    setError('')
    setFailed('')
    setPending(question)
    try {
      const r = await api(`/projects/${id}/chat`, json('POST', { message: question }))
      setMessages((m) => [...m, r.question, r.reply])
      if (r.context) setContext(r.context)
    } catch (e) {
      setError(e.message)
      setFailed(question)
      setInput((current) => current || question)       // keep the question so nothing typed is lost
    } finally {
      setPending('')
      box.current?.focus()
    }
  }

  async function clearChat() {
    if (!window.confirm('Clear this conversation? Your project data is not affected.')) return
    try {
      await api(`/projects/${id}/chat`, { method: 'DELETE' })
      setMessages([])
      setError('')
      setFailed('')
    } catch (e) {
      setError(e.message)
    }
  }

  const focus = context?.focus
  const starters = context?.starterPrompts?.length ? context.starterPrompts : ['Help me plan the first step', 'How can I keep my scope manageable?', 'What should I focus on this week?']

  return (
    <div className="page-stack mentor-page mentor-v2">
      <Link to={`/projects/${id}`} className="back-link"><ArrowLeft size={15} /> Back to project</Link>
      <section className="mentor-shell">
        <header className="mentor-header">
          <div className="mentor-avatar"><Bot size={20} /></div>
          <div className="mentor-title">
            <h2>Your project mentor</h2>
            <p><span className="status-dot" /> Grounded in {project?.title || 'your project'}</p>
          </div>
          <nav className="mentor-links" aria-label="Related pages">
            <Link to={`/projects/${id}/check-in`}><CalendarCheck size={15} /> Weekly check-in</Link>
            <Link to={`/projects/${id}/progress`}><MapIcon size={15} /> Progress roadmap</Link>
          </nav>
          {messages.length > 0 && <button className="mentor-clear" onClick={clearChat} disabled={!!pending} title="Clear conversation"><Trash2 size={15} /><span>Clear</span></button>}
          <span className="mentor-ai-badge"><Sparkles size={13} /> AI MENTOR</span>
        </header>

        <div className="mentor-context">
          {!context ? <span className="muted">{loading ? 'Loading your project…' : 'Project context unavailable'}</span>
            : !context.hasPlan ? <span>No plan yet. <Link to={`/projects/${id}`}>Generate your blueprint</Link> for tailored guidance.</span>
              : <>
                <div className="mc-item"><small>Week</small><b>{context.week} of {context.plannedWeeks}</b></div>
                <div className="mc-item mc-pace">
                  <small>Progress</small>
                  <div className="mc-bar" role="progressbar" aria-label="Your progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow={context.overallProgress}>
                    <span style={{ width: `${context.overallProgress}%` }} />
                    <i style={{ left: `${context.expectedProgress}%` }} title={`Planned pace ${context.expectedProgress}%`} />
                  </div>
                  <b>{context.overallProgress}% <em>/ {context.expectedProgress}% planned</em></b>
                </div>
                <div className="mc-item mc-focus">
                  <small>Focus</small>
                  {focus ? <b>{focus.title} <span className={`mc-state ${focus.state}`}>{focus.state === 'behind' && <TriangleAlert size={12} />}{STATE_LABEL[focus.state]}</span></b> : <b>All milestones done</b>}
                </div>
                {context.reviewRecommended && <Link className="mc-review" to={`/projects/${id}/progress`}>Plan review suggested →</Link>}
              </>}
        </div>

        <div className="chat-stream" aria-live="polite">
          {!loading && messages.length === 0 && !pending && (
            <div className="mentor-welcome">
              <div className="welcome-bot"><Bot size={22} /></div>
              <h3>What are you working through?</h3>
              <p>Ask about a technical decision, your next milestone, or a challenge you've hit. I'll keep your project context in mind.</p>
              <div className="prompt-suggestions">
                {starters.map((t) => <button key={t} onClick={() => ask(t)}>{t}<ArrowUp size={13} /></button>)}
              </div>
            </div>
          )}
          {messages.map((m, i) => (
            <div className={`chat-message ${m.role === 'user' ? 'from-user' : 'from-ai'}`} key={m.id || i}>
              <div className="chat-avatar">{m.role === 'user' ? <UserRound size={15} /> : <Bot size={15} />}</div>
              <div className="chat-bubble">
                <span className="chat-author">{m.role === 'user' ? 'You' : 'Project mentor'}<time>{timeOf(m.createdAt)}</time></span>
                {m.role === 'user' ? <p>{m.content}</p> : <div className="chat-answer"><Answer text={m.content || m.answer} /></div>}
                {m.suggestedNextSteps?.length > 0 && (
                  <div className="next-steps">
                    <b>Possible next steps</b>
                    <ul>{m.suggestedNextSteps.map((s, j) => (
                      <li key={j}><span>{s}</span><button onClick={() => ask(`How do I do this: ${s}`)} disabled={!!pending}>Ask how</button></li>
                    ))}</ul>
                  </div>
                )}
              </div>
            </div>
          ))}
          {pending && (
            <>
              <div className="chat-message from-user pending">
                <div className="chat-avatar"><UserRound size={15} /></div>
                <div className="chat-bubble"><span className="chat-author">You</span><p>{pending}</p></div>
              </div>
              <div className="typing"><span /><span /><span /> Thinking about your project…</div>
            </>
          )}
          <div ref={end} />
        </div>

        {error && (
          <div className="alert alert-error chat-error" role="alert">
            <TriangleAlert size={16} />
            <span>{error}</span>
            {failed && <button onClick={() => ask(failed)} disabled={!!pending}><RotateCcw size={13} /> Retry</button>}
          </div>
        )}
        <form className="chat-composer" onSubmit={(e) => { e.preventDefault(); ask() }}>
          <textarea ref={box} value={input} onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask() } }}
            rows="1" placeholder="Ask about your project…" maxLength="2000" aria-label="Your question" />
          <button disabled={!!pending || !input.trim()} aria-label="Send message"><ArrowUp size={18} /></button>
          <small>Enter to send · Shift + Enter for a new line{input.length > 1500 ? ` · ${2000 - input.length} characters left` : ''}</small>
        </form>
      </section>
    </div>
  )
}
