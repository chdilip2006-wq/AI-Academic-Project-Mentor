import { useEffect, useMemo, useState } from 'react'
import { ArrowUp, MessageCircle, Search, Users } from 'lucide-react'
import { api, json } from '../services/api'
import { useAuth } from '../contexts/AuthContext'

export default function Messages() {
  const { user } = useAuth()
  const [contacts, setContacts] = useState([])
  const [conversations, setConversations] = useState([])
  const [selected, setSelected] = useState(null)
  const [projectId, setProjectId] = useState('')
  const [messages, setMessages] = useState([])
  const [draft, setDraft] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function refreshConversations() {
    const result = await api('/messages')
    setConversations(result.conversations || [])
    return result.conversations || []
  }
  useEffect(() => {
    Promise.all([api('/messages/contacts'), api('/messages')]).then(([people, chats]) => {
      setContacts(people.contacts || []); setConversations(chats.conversations || [])
    }).catch(e => setError(e.message)).finally(() => setLoading(false))
  }, [])

  const visibleContacts = useMemo(() => contacts.filter(person => `${person.name} ${person.email} ${person.role}`.toLowerCase().includes(query.toLowerCase())), [contacts, query])
  const selectedConversation = selected && conversations.find(chat => chat.contact?.uid === selected.uid && (chat.projectId || '') === projectId)

  function choose(person, project = person.projects?.[0]?.id || '') {
    const chat = conversations.find(item => item.contact?.uid === person.uid && (item.projectId || '') === (project || ''))
    setSelected(person); setProjectId(project || ''); setMessages([]); setError('')
    if (chat) api(`/messages/${chat.id}`).then(result => setMessages(result.messages || [])).catch(e => setError(e.message))
  }

  useEffect(() => {
    if (!selectedConversation?.id) return
    const timer = setInterval(() => api(`/messages/${selectedConversation.id}`).then(result => setMessages(result.messages || [])).catch(() => {}), 4000)
    return () => clearInterval(timer)
  }, [selectedConversation?.id])

  async function send(event) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || !selected || busy) return
    setBusy(true); setError('')
    try {
      if (selectedConversation) {
        const result = await api(`/messages/${selectedConversation.id}`, json('POST', { text }))
        setMessages(current => [...current, result.message])
      } else {
        const result = await api('/messages', json('POST', { recipientId: selected.uid, projectId: projectId || undefined, text }))
        setMessages([result.message]); await refreshConversations()
      }
      setDraft('')
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  if (loading) return <div className="loading-card">Loading mapped contacts…</div>
  return <div className="page-stack"><div className="page-intro"><div className="intro-icon"><MessageCircle size={20}/></div><div><span className="eyebrow">PROJECT COMMUNICATION</span><h2>Messages</h2><p>Chat with people connected to your projects and role.</p></div></div>
    {error && <div className="alert alert-error">{error}</div>}
    <section className="messages-shell form-card">
      <aside className="messages-contacts"><div className="messages-title"><h3><Users size={17}/> People you can message</h3><span className="count-badge">{contacts.length}</span></div><label className="search-box"><Search size={15}/><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search people"/></label>
        {visibleContacts.length ? visibleContacts.map(person => <button className={`message-contact ${selected?.uid === person.uid ? 'selected' : ''}`} key={person.uid} onClick={() => choose(person)}><span className="student-avatar">{(person.name || 'U')[0].toUpperCase()}</span><span><b>{person.name}</b><small>{person.role}{person.projects?.length ? ` · ${person.projects.length} shared project${person.projects.length === 1 ? '' : 's'}` : ' · Admin'}</small></span></button>) : <p className="muted small">No mapped contacts found.</p>}
      </aside>
      <div className="message-thread">{selected ? <>
        <header className="message-thread-head"><span className="student-avatar">{(selected.name || 'U')[0].toUpperCase()}</span><div><b>{selected.name}</b><small>{selected.role}{projectId ? ` · ${selected.projects?.find(item => item.id === projectId)?.title || 'Project'}` : ''}</small></div>
          {selected.projects?.length > 1 && <select aria-label="Project conversation" value={projectId} onChange={event => choose(selected, event.target.value)}>{selected.projects.map(project => <option key={project.id} value={project.id}>{project.title}</option>)}</select>}
        </header>
        <div className="message-history">{messages.length ? messages.map(message => <div className={`message-bubble ${message.senderId === user?.uid ? 'mine' : ''}`} key={message.id}><p>{message.text}</p><small>{message.senderId === user?.uid ? 'You' : selected.name} · {message.createdAt ? new Date(message.createdAt).toLocaleString() : 'Just now'}</small></div>) : <div className="message-empty"><MessageCircle size={24}/><b>Start a conversation</b><span>Messages are visible only to the mapped project participants.</span></div>}</div>
        <form className="message-composer" onSubmit={send}><textarea rows="2" maxLength="4000" value={draft} onChange={event => setDraft(event.target.value)} placeholder={`Message ${selected.name}…`} /><button className="button button-primary" disabled={busy || !draft.trim()} aria-label="Send message">{busy ? 'Sending…' : <ArrowUp size={17}/>}</button></form>
      </> : <div className="message-empty"><MessageCircle size={28}/><b>Select someone to message</b><span>Students see project teammates and assigned faculty. Faculty see assigned project teams. Admins can contact all accounts.</span></div>}</div>
    </section>
  </div>
}
