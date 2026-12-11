import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUp, Bot, Check, FileText, Sparkles, UserRound, X } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, json } from '../services/api'

function describeAction(action) {
  const p = action?.payload || {}
  if (action?.type === 'update_project') return `Update project details${p.title ? `: title → “${p.title}”` : ''}${p.idea ? ' and description' : ''}`
  if (action?.type === 'update_milestone') return `Update milestone ${p.milestoneOrder}${p.status ? ` to ${p.status}` : ''}${p.progress != null ? ` (${p.progress}% complete)` : ''}`
  if (action?.type === 'record_progress') return `Record this progress: ${p.summary || ''}`
  if (action?.type === 'generate_document') return `Generate a ${String(p.type || 'project').replaceAll('-', ' ')} document`
  if (action?.type === 'create_project') return `Create project: ${p.title || 'Untitled project'}`
  return 'Apply the proposed project action'
}

export default function Mentor() {
  const { id } = useParams()
  const [messages, setMessages] = useState([])
  const [project, setProject] = useState(null)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [workingId, setWorkingId] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const end = useRef(null)

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const [chat, projectData] = await Promise.all([api(`/projects/${id}/chat`), api(`/projects/${id}`)])
        if (active) { setMessages(chat.messages); setProject(projectData.project) }
      } catch (e) { if (active) setError(e.message) }
    }
    load()
    return () => { active = false }
  }, [id])

  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, busy])

  async function send(e) {
    e.preventDefault()
    if (!input.trim() || busy) return
    const question = input.trim()
    setInput(''); setError(''); setNotice('')
    setMessages(m => [...m, { role: 'user', content: question, local: true }])
    setBusy(true)
    try {
      const result = await api(`/projects/${id}/chat`, json('POST', { message: question }))
      setMessages(m => [...m.filter(x => !x.local), { role: 'user', content: question }, result.reply])
    } catch (e) { setError(e.message); setMessages(m => m.filter(x => !x.local)) }
    finally { setBusy(false) }
  }

  async function handleAction(message, operation) {
    setWorkingId(message.id); setError(''); setNotice('')
    try {
      const result = await api(`/projects/${id}/chat/${message.id}/${operation}`, json('POST', {}))
      setMessages(items => items.map(item => item.id === message.id ? { ...item, actionStatus: operation === 'confirm' ? 'completed' : 'cancelled', actionResult: result } : item))
      setNotice(result.message || (operation === 'confirm' ? 'Action completed.' : 'Action cancelled.'))
      if (result.project?.id === id) setProject(result.project)
    } catch (e) { setError(e.message) }
    finally { setWorkingId('') }
  }

  return <div className="page-stack mentor-page">
    <Link to={`/projects/${id}`} className="back-link"><ArrowLeft size={15}/> Back to project</Link>
    <section className="mentor-shell">
      <header className="mentor-header"><div className="mentor-avatar"><Bot size={20}/></div><div><h2>Your project mentor</h2><p><span className="status-dot"/> Grounded in {project?.title || 'your project'}</p></div><Link to={`/projects/${id}/adjust-plan`} className="text-link">Review plan</Link><span className="mentor-ai-badge"><Sparkles size={13}/> AI MENTOR</span></header>
      <div className="chat-context"><b>Project context</b><span>{project?.title || 'Loading project…'}</span><small>{project?.blueprint ? 'Blueprint · milestones · your progress' : 'Generate a blueprint to get more tailored guidance'}</small></div>
      <div className="chat-stream">
        {messages.length === 0 && <div className="mentor-welcome"><div className="welcome-bot"><Bot size={22}/></div><h3>What are you working through?</h3><p>Ask about a technical decision, your next milestone, or a challenge. I’ll use your project context and can prepare changes for your approval.</p><div className="prompt-suggestions">{['Help me plan the first step', 'How can I keep my scope manageable?', 'What should I focus on this week?'].map(t => <button key={t} onClick={() => setInput(t)}>{t}<ArrowUp size={13}/></button>)}</div></div>}
        {messages.map((m, i) => <div className={`chat-message ${m.role === 'user' ? 'from-user' : 'from-ai'}`} key={m.id || i}><div className="chat-avatar">{m.role === 'user' ? <UserRound size={15}/> : <Bot size={15}/>}</div><div className="chat-bubble"><span className="chat-author">{m.role === 'user' ? 'You' : 'Project mentor'}</span><p>{m.content || m.answer}</p>
          {m.suggestedNextSteps?.length > 0 && <div className="next-steps"><b>Possible next steps</b><ul>{m.suggestedNextSteps.map((step, j) => <li key={j}>{step}</li>)}</ul></div>}
          {m.action && <div className="mentor-action-card"><div className="mentor-action-heading"><FileText size={16}/><b>Action for your approval</b></div><p>{describeAction(m.action)}</p>{m.actionStatus === 'pending' ? <div className="mentor-action-buttons"><button className="button button-primary" disabled={!!workingId} onClick={() => handleAction(m, 'confirm')}><Check size={15}/>{workingId === m.id ? 'Applying…' : 'Confirm'}</button><button className="button button-light" disabled={!!workingId} onClick={() => handleAction(m, 'cancel')}><X size={15}/>Cancel</button></div> : <small className="muted">{m.actionStatus === 'completed' ? (m.actionResult?.message || 'Completed') : m.actionStatus === 'cancelled' ? 'Cancelled' : m.actionStatus === 'processing' ? 'Action is being applied…' : m.actionStatus}</small>}{m.actionResult?.project?.id && m.actionResult.project.id !== id && <Link className="text-link" to={`/projects/${m.actionResult.project.id}`}>Open created project</Link>}</div>}
        </div></div>)}
        {busy && <div className="typing"><span/><span/><span/> Thinking about your project…</div>}<div ref={end}/>
      </div>
      {error && <div className="alert alert-error chat-error">{error}</div>}{notice && <div className="alert alert-success chat-error">{notice}</div>}
      <form className="chat-composer" onSubmit={send}><textarea value={input} onChange={e => setInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(e) } }} rows="1" placeholder="Ask about your project…" maxLength="4000"/><button disabled={busy || !input.trim()} aria-label="Send message"><ArrowUp size={18}/></button><small>Enter to send · Shift + Enter for a new line</small></form>
    </section>
  </div>
}
