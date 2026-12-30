import { Component, useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUp, Bot, Check, FileText, Menu, Mic, MicOff, Paperclip, Plus, Sparkles, UserRound, X } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, json } from '../services/api'

function describeAction(action) {
  const p = action?.payload || {}
  if (action?.type === 'update_project') return `Update project details${p.title ? `: title → “${p.title}”` : ''}${p.idea ? ' and description' : ''}`
  if (action?.type === 'update_milestone') return `Update milestone ${p.milestoneOrder}${p.status ? ` to ${p.status}` : ''}${p.progress != null ? ` (${p.progress}% complete)` : ''}`
  if (action?.type === 'record_progress') return `Record this progress: ${p.summary || ''}`
  if (action?.type === 'generate_document') return `Generate a ${String(p.type || 'project').replaceAll('-', ' ')} document`
  if (action?.type === 'save_document') return `Save “${p.title || 'this report'}” to Saved Documents`
  if (action?.type === 'complete_milestone_and_save_report') return `Mark Milestone ${p.milestoneOrder} completed, record your update, and generate and save its report`
  if (action?.type === 'save_milestone_report') return `Generate and save a report using the actual details for Milestone ${p.milestoneOrder}`
  if (action?.type === 'create_project') return `Create project: ${p.title || 'Untitled project'}`
  return 'Apply the proposed project action'
}

function renderMentorText(value) {
  if (value == null) return ''
  if (typeof value === 'string' || typeof value === 'number') return value
  if (Array.isArray(value)) return value.map((item, index) => <span key={index}>{index > 0 ? ', ' : ''}{renderMentorText(item)}</span>)
  if (typeof value === 'object') {
    if (value.title || value.description) return <>{value.title && <strong>{String(value.title)}</strong>}{value.title && value.description ? ': ' : ''}{value.description && String(value.description)}</>
    return JSON.stringify(value)
  }
  return String(value)
}

class MentorErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) { return { error } }

  componentDidCatch(error, info) {
    console.error('Project mentor screen crashed.', error, info.componentStack)
  }

  render() {
    if (this.state.error) return <section className="form-card mentor-crash-fallback"><Bot size={22}/><h2>The project mentor hit an error</h2><p>{this.state.error.message || 'An unexpected screen error occurred.'}</p><button className="button button-primary" onClick={() => window.location.reload()}>Reload mentor</button></section>
    return this.props.children
  }
}

function MentorPage() {
  const { id } = useParams()
  const [messages, setMessages] = useState([])
  const [sessions, setSessions] = useState([])
  const [sessionId, setSessionId] = useState('')
  const [sessionsOpen, setSessionsOpen] = useState(false)
  const [sessionsBusy, setSessionsBusy] = useState(false)
  const [project, setProject] = useState(null)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [workingId, setWorkingId] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [voiceSupported, setVoiceSupported] = useState(false)
  const [voiceMode, setVoiceMode] = useState(false)
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [projectFiles, setProjectFiles] = useState([])
  const [attachedFiles, setAttachedFiles] = useState([])
  const [uploadingFiles, setUploadingFiles] = useState(false)
  const fileInputRef = useRef(null)
  const end = useRef(null)
  const recorderRef = useRef(null)
  const audioStreamRef = useRef(null)
  const audioContextRef = useRef(null)
  const audioFrameRef = useRef(null)
  const audioPlaybackRef = useRef(null)
  const recordingStartedAtRef = useRef(0)
  const voiceModeRef = useRef(false)
  const busyRef = useRef(false)
  const sendMessageRef = useRef(null)
  const sessionProjectRef = useRef('')
  const currentSessionRef = useRef('')

  useEffect(() => {
    let active = true
    async function load() {
      try {
        setSessionId('')
        currentSessionRef.current = ''
        const [sessionData, projectData, documentData] = await Promise.all([api(`/projects/${id}/chat/sessions`), api(`/projects/${id}`), api(`/projects/${id}/documents`).catch(() => ({ documents: [] }))])
        if (!active) return
        let available = Array.isArray(sessionData.sessions) ? sessionData.sessions.filter(item => item && typeof item.id === 'string') : []
        if (!available.length) {
          const created = await api(`/projects/${id}/chat/sessions`, json('POST', {}))
          available = [created.session]
        }
        if (active) {
          sessionProjectRef.current = id
          currentSessionRef.current = available[0].id
          setProject(projectData.project)
          setProjectFiles((documentData.documents || []).filter(item => item.type === 'supporting-file'))
          setSessions(available)
          setSessionId(available[0].id)
        }
      } catch (e) { if (active) setError(e.message) }
    }
    load()
    return () => { active = false }
  }, [id])

  useEffect(() => {
    if (!sessionId || sessionProjectRef.current !== id) return undefined
    let active = true
    setMessages([])
    api(`/projects/${id}/chat?sessionId=${encodeURIComponent(sessionId)}`)
      .then(result => { if (active) setMessages(Array.isArray(result.messages) ? result.messages : []) })
      .catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [id, sessionId])

  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, busy])

  useEffect(() => {
    setVoiceSupported(!!(navigator.mediaDevices?.getUserMedia && window.MediaRecorder && (window.AudioContext || window.webkitAudioContext)))
    return () => {
      voiceModeRef.current = false
      if (audioFrameRef.current) cancelAnimationFrame(audioFrameRef.current)
      if (recorderRef.current?.state !== 'inactive') recorderRef.current?.stop()
      audioStreamRef.current?.getTracks().forEach(track => track.stop())
      audioContextRef.current?.close().catch(() => {})
      if (audioPlaybackRef.current) { audioPlaybackRef.current.pause(); URL.revokeObjectURL(audioPlaybackRef.current.src) }
    }
  }, [])

  function stopRecording() {
    if (audioFrameRef.current) cancelAnimationFrame(audioFrameRef.current)
    audioFrameRef.current = null
    const recorder = recorderRef.current
    if (recorder && recorder.state !== 'inactive') recorder.stop()
  }

  async function startListening() {
    if (!voiceModeRef.current || busyRef.current || recorderRef.current?.state === 'recording') return
    try {
      setError('')
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!voiceModeRef.current) { stream.getTracks().forEach(track => track.stop()); return }
      audioStreamRef.current = stream
      const mimeType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'].find(type => window.MediaRecorder.isTypeSupported(type))
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
      recorderRef.current = recorder
      const chunks = []
      recorder.ondataavailable = event => { if (event.data?.size) chunks.push(event.data) }
      recorder.onstop = async () => {
        setListening(false)
        stream.getTracks().forEach(track => track.stop())
        audioStreamRef.current = null
        audioContextRef.current?.close().catch(() => {})
        audioContextRef.current = null
        recorderRef.current = null
        if (!voiceModeRef.current || !chunks.length) return
        try {
          const audio = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' })
          const form = new FormData()
          form.append('audio', audio, `mentor-recording.${audio.type.includes('mp4') ? 'mp4' : 'webm'}`)
          const result = await api(`/projects/${id}/voice/transcribe`, { method: 'POST', body: form })
          const transcript = (result.transcript || '').trim()
          if (transcript && voiceModeRef.current) {
            setInput(transcript)
            sendMessageRef.current?.(transcript, true)
          } else if (voiceModeRef.current) {
            setError('I didn’t catch that. Please try speaking again.')
            window.setTimeout(startListening, 350)
          }
        } catch (e) {
          if (voiceModeRef.current) { setError(e.message); window.setTimeout(startListening, 700) }
        }
      }
      recorder.start(250)
      recordingStartedAtRef.current = Date.now()
      setListening(true)
      const AudioContextClass = window.AudioContext || window.webkitAudioContext
      const context = new AudioContextClass()
      audioContextRef.current = context
      const analyser = context.createAnalyser()
      analyser.fftSize = 512
      context.createMediaStreamSource(stream).connect(analyser)
      const samples = new Uint8Array(analyser.fftSize)
      let speechStartedAt = 0
      let lastSoundAt = 0
      const detectPause = () => {
        if (recorderRef.current !== recorder || recorder.state !== 'recording') return
        analyser.getByteTimeDomainData(samples)
        let energy = 0
        for (const sample of samples) { const value = (sample - 128) / 128; energy += value * value }
        const isSound = Math.sqrt(energy / samples.length) > 0.018
        if (isSound) { if (!speechStartedAt) speechStartedAt = Date.now(); lastSoundAt = Date.now() }
        const now = Date.now()
        if ((speechStartedAt && now - lastSoundAt > 1100 && now - speechStartedAt > 500) || now - recordingStartedAtRef.current > 25000) {
          stopRecording()
          return
        }
        audioFrameRef.current = requestAnimationFrame(detectPause)
      }
      audioFrameRef.current = requestAnimationFrame(detectPause)
    } catch (e) {
      setListening(false)
      setError(e.name === 'NotAllowedError' ? 'Allow microphone access to use voice input. You can still type your message.' : 'Could not start microphone recording. You can still type your message.')
    }
  }

  function toggleVoice() {
    if (voiceModeRef.current && speaking) {
      if (audioPlaybackRef.current) { audioPlaybackRef.current.pause(); URL.revokeObjectURL(audioPlaybackRef.current.src); audioPlaybackRef.current = null }
      setSpeaking(false)
      setListening(false)
      setError('')
      window.setTimeout(startListening, 100)
      return
    }
    const next = !voiceModeRef.current
    voiceModeRef.current = next
    setVoiceMode(next)
    setError('')
    if (next) startListening()
    else {
      stopRecording()
      if (audioPlaybackRef.current) { audioPlaybackRef.current.pause(); URL.revokeObjectURL(audioPlaybackRef.current.src); audioPlaybackRef.current = null }
      setListening(false); setSpeaking(false)
    }
  }

  function speakMentorReply(text) {
    if (!text) return false
    setSpeaking(true)
    api(`/projects/${id}/voice/speak`, { ...json('POST', { text }), responseType: 'blob' }).then(blob => {
      if (!voiceModeRef.current) { setSpeaking(false); return }
      const audio = new Audio(URL.createObjectURL(blob))
      audioPlaybackRef.current = audio
      audio.onended = () => { URL.revokeObjectURL(audio.src); audioPlaybackRef.current = null; setSpeaking(false); if (voiceModeRef.current) window.setTimeout(startListening, 250) }
      audio.onerror = () => { URL.revokeObjectURL(audio.src); audioPlaybackRef.current = null; setSpeaking(false); if (voiceModeRef.current) { setError('Could not play the mentor’s voice reply.'); window.setTimeout(startListening, 600) } }
      return audio.play()
    }).catch(e => { setSpeaking(false); if (voiceModeRef.current) { setError(e.message); window.setTimeout(startListening, 700) } })
    return true
  }

  async function sendMessage(rawText, speakReply = false, fileIds = attachedFiles.map(file => file.id)) {
    const question = rawText.trim()
    if (!question || busyRef.current || !sessionId) return
    const requestSessionId = sessionId
    setInput(''); setError(''); setNotice('')
    const normalizedCommand = question.toLowerCase().replace(/[.,!?]+/g, '').trim()
    const confirmation = /^(i confirm|yes|yes please|yeah|okay|ok|okay confirm|please confirm|confirm|confirmed|approve|approved|please do|do it|go ahead|go ahead please|proceed|continue|sure)$/.test(normalizedCommand)
    const cancellation = /^(no|no thanks|cancel|cancel it|please cancel|reject|decline|stop)$/.test(normalizedCommand)
    const pendingAction = [...messages].reverse().find(message => message?.role === 'assistant' && message.action && message.actionStatus === 'pending')
    if (pendingAction && (confirmation || cancellation)) {
      setMessages(items => [...items, { role: 'user', content: question }])
      busyRef.current = true; setBusy(true)
      try {
        const result = await handleAction(pendingAction, confirmation ? 'confirm' : 'cancel')
        if (speakReply || voiceModeRef.current) speakMentorReply(result?.message || (confirmation ? 'Confirmed.' : 'Cancelled.'))
      } finally {
        busyRef.current = false; setBusy(false)
      }
      return
    }
    setMessages(m => [...m, { role: 'user', content: question, local: true }])
    busyRef.current = true; setBusy(true)
    let responseSpoken = false
    try {
      const usedAttachments = attachedFiles.filter(file => fileIds.includes(file.id)).map(file => ({ id: file.id, filename: file.filename, extractionStatus: file.extractionStatus }))
      const result = await api(`/projects/${id}/chat`, json('POST', { message: question, sessionId: requestSessionId, fileIds }))
      if (currentSessionRef.current === requestSessionId) setMessages(m => [...m.filter(x => !x.local), { role: 'user', content: question, attachments: usedAttachments }, result.reply])
      setAttachedFiles(items => items.filter(file => !fileIds.includes(file.id)))
      if (result.session) setSessions(items => [result.session, ...items.filter(item => item.id !== result.session.id)].sort((a, b) => String(b.updatedAt || '').localeCompare(String(a.updatedAt || ''))))
      const replyText = result.reply?.content || result.reply?.answer
      if ((speakReply || voiceModeRef.current) && replyText) responseSpoken = speakMentorReply(replyText)
    } catch (e) {
      setError(e.message)
      if (currentSessionRef.current === requestSessionId) setMessages(m => m.filter(x => !x.local))
    }
    finally {
      busyRef.current = false; setBusy(false)
      if (speakReply && voiceModeRef.current && !responseSpoken) window.setTimeout(startListening, 250)
    }
  }

  sendMessageRef.current = sendMessage

  function send(e) {
    e.preventDefault()
    if (!input.trim()) return
    sendMessage(input, voiceModeRef.current)
  }

  async function uploadFiles(event) {
    const selected = Array.from(event.target.files || [])
    event.target.value = ''
    if (!selected.length) return
    setUploadingFiles(true); setError('')
    try {
      const results = await Promise.all(selected.map(async file => {
        const form = new FormData(); form.append('file', file)
        const result = await api(`/projects/${id}/files`, { method: 'POST', body: form })
        return result.document
      }))
      setProjectFiles(current => [...results, ...current])
      setAttachedFiles(current => [...current, ...results].slice(0, 5))
      if (results.length + attachedFiles.length > 5) setNotice('Only five files can be attached to one message. Extra uploads remain available in project documents.')
    } catch (e) { setError(e.message) }
    finally { setUploadingFiles(false) }
  }

  async function createNewChat() {
    setSessionsBusy(true); setError('')
    try {
      const result = await api(`/projects/${id}/chat/sessions`, json('POST', {}))
      sessionProjectRef.current = id
      currentSessionRef.current = result.session.id
      setSessions(items => [result.session, ...items])
      setMessages([]); setSessionId(result.session.id); setSessionsOpen(false)
    } catch (e) { setError(e.message) }
    finally { setSessionsBusy(false) }
  }

  function openSession(session) {
    currentSessionRef.current = session.id
    setMessages([])
    setSessionId(session.id)
    setSessionsOpen(false)
  }

  async function handleAction(message, operation) {
    setWorkingId(message.id); setError(''); setNotice('')
    try {
      const result = await api(`/projects/${id}/chat/${message.id}/${operation}`, json('POST', {}))
      setMessages(items => items.map(item => item.id === message.id ? { ...item, actionStatus: operation === 'confirm' ? 'completed' : 'cancelled', actionResult: result } : item))
      setNotice(result.message || (operation === 'confirm' ? 'Action completed.' : 'Action cancelled.'))
      if (result.project?.id === id) setProject(result.project)
      return result
    } catch (e) { setError(e.message); return { message: e.message, error: true } }
    finally { setWorkingId('') }
  }

  return <div className="page-stack mentor-page">
    <Link to={`/projects/${id}`} className="back-link"><ArrowLeft size={15}/> Back to project</Link>
    {sessionsOpen && <button className="mentor-sessions-scrim" aria-label="Close conversation list" onClick={() => setSessionsOpen(false)}/>}
    <aside className={`mentor-sessions-drawer ${sessionsOpen ? 'open' : ''}`} aria-label="Saved mentor conversations" aria-hidden={!sessionsOpen}>
      <div className="mentor-sessions-heading"><div><span className="eyebrow">PROJECT MENTOR</span><h3>Chats</h3></div><button className="icon-button" onClick={() => setSessionsOpen(false)} aria-label="Close chats"><X size={18}/></button></div>
      <button className="mentor-new-chat" onClick={createNewChat} disabled={sessionsBusy || busy}>{sessionsBusy ? 'Creating chat…' : <><Plus size={17}/>New chat</>}</button>
      <div className="mentor-session-list">{sessions.map(session => <button key={session.id} disabled={busy} className={`mentor-session-item ${session.id === sessionId ? 'selected' : ''}`} onClick={() => openSession(session)}><span>{session.title || 'New chat'}</span><small>{session.updatedAt ? new Date(session.updatedAt).toLocaleDateString() : ''}</small></button>)}</div>
    </aside>
    <section className="mentor-shell">
      <header className="mentor-header"><button className="mentor-session-menu" onClick={() => setSessionsOpen(true)} aria-label="Open saved chats" title="Saved chats"><Menu size={19}/></button><div className="mentor-avatar"><Bot size={20}/></div><div><h2>Your project mentor</h2><p><span className="status-dot"/> Grounded in {renderMentorText(project?.title || 'your project')}</p></div><Link to={`/projects/${id}/adjust-plan`} className="text-link">Review plan</Link><span className="mentor-ai-badge"><Sparkles size={13}/> AI MENTOR</span></header>
      <div className="chat-context"><b>Project context</b><span>{renderMentorText(project?.title || 'Loading project…')}</span><small>{project?.blueprint ? 'Blueprint · milestones · your progress' : 'Generate a blueprint to get more tailored guidance'}</small></div>
      <div className="chat-stream">
        {messages.length === 0 && <div className="mentor-welcome"><div className="welcome-bot"><Bot size={22}/></div><h3>What are you working through?</h3><p>Ask about a technical decision, your next milestone, or a challenge. I’ll use your project context and can prepare changes for your approval.</p><div className="prompt-suggestions">{['Help me plan the first step', 'How can I keep my scope manageable?', 'What should I focus on this week?'].map(t => <button key={t} onClick={() => setInput(t)}>{t}<ArrowUp size={13}/></button>)}</div></div>}
        {messages.map((m, i) => <div className={`chat-message ${m.role === 'user' ? 'from-user' : 'from-ai'}`} key={m.id || i}><div className="chat-avatar">{m.role === 'user' ? <UserRound size={15}/> : <Bot size={15}/>}</div><div className="chat-bubble"><span className="chat-author">{m.role === 'user' ? 'You' : 'Project mentor'}</span><p>{renderMentorText(m.content || m.answer)}</p>{Array.isArray(m.attachments) && m.attachments.length > 0 && <div className="mentor-message-files">{m.attachments.map(file => <span key={file.id}><FileText size={12}/>{file.filename}</span>)}</div>}
          {Array.isArray(m.suggestedNextSteps) && m.suggestedNextSteps.length > 0 && <div className="next-steps"><b>Possible next steps</b><ul>{m.suggestedNextSteps.map((step, j) => <li key={j}>{renderMentorText(step)}</li>)}</ul></div>}
          {m.action && <div className="mentor-action-card"><div className="mentor-action-heading"><FileText size={16}/><b>Action for your approval</b></div><p>{describeAction(m.action)}</p>{m.actionStatus === 'pending' ? <div className="mentor-action-buttons"><button className="button button-primary" disabled={!!workingId} onClick={() => handleAction(m, 'confirm')}><Check size={15}/>{workingId === m.id ? 'Applying…' : 'Confirm'}</button><button className="button button-light" disabled={!!workingId} onClick={() => handleAction(m, 'cancel')}><X size={15}/>Cancel</button></div> : <small className="muted">{m.actionStatus === 'completed' ? (m.actionResult?.message || 'Completed') : m.actionStatus === 'cancelled' ? 'Cancelled' : m.actionStatus === 'processing' ? 'Action is being applied…' : m.actionStatus}</small>}{m.action.type === 'save_document' && m.actionStatus === 'completed' && <Link className="text-link" to={`/projects/${id}/documents`}>Open Saved Documents</Link>}{m.actionResult?.project?.id && m.actionResult.project.id !== id && <Link className="text-link" to={`/projects/${m.actionResult.project.id}`}>Open created project</Link>}</div>}
        </div></div>)}
        {busy && <div className="typing"><span/><span/><span/> Thinking about your project…</div>}<div ref={end}/>
      </div>
      {error && <div className="alert alert-error chat-error">{error}</div>}{notice && <div className="alert alert-success chat-error">{notice}</div>}
      {voiceMode && <div className="mentor-voice-status" role="status">{listening ? 'Listening… pause when you finish speaking.' : speaking ? 'Speaking the reply… tap the microphone to stop and ask something.' : busy ? 'Preparing your reply…' : 'Voice chat is on. You can speak when the microphone is ready.'} Deepgram processes your voice; your transcript and mentor reply appear in this chat.</div>}
      <form className="chat-composer" onSubmit={send}><div className="mentor-attachment-row">{attachedFiles.map(file => <span className="mentor-attachment-chip" key={file.id}><FileText size={12}/>{file.filename}<button type="button" aria-label={`Remove ${file.filename}`} onClick={() => setAttachedFiles(items => items.filter(item => item.id !== file.id))}><X size={12}/></button></span>)}{projectFiles.some(file => !attachedFiles.some(item => item.id === file.id)) && <select className="mentor-file-select" value="" disabled={attachedFiles.length >= 5} onChange={event => { const file = projectFiles.find(item => item.id === event.target.value); if (file) setAttachedFiles(items => [...items, file]); event.target.value = '' }}><option value="">Attach a saved project file…</option>{projectFiles.filter(file => !attachedFiles.some(item => item.id === file.id)).map(file => <option key={file.id} value={file.id}>{file.filename}</option>)}</select>}</div><textarea value={input} onChange={e => setInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(e) } }} rows="1" placeholder="Ask about your project…" maxLength="4000"/><input ref={fileInputRef} type="file" multiple hidden onChange={uploadFiles}/><button type="button" className="mentor-attach-button" disabled={uploadingFiles || attachedFiles.length >= 5} onClick={() => fileInputRef.current?.click()} aria-label="Attach project files" title="Attach up to five project files">{uploadingFiles ? <span className="spinner"/> : <Paperclip size={17}/>}</button><button type="button" className={`mentor-voice-button ${voiceMode ? 'active' : ''} ${speaking ? 'speaking' : ''}`} disabled={!voiceSupported} onClick={toggleVoice} aria-label={speaking ? 'Stop mentor speech and ask a question' : voiceMode ? 'Stop voice chat' : 'Start voice chat'} title={!voiceSupported ? 'Microphone recording is not supported in this browser' : speaking ? 'Tap to stop the reply and start listening' : voiceMode ? 'Stop voice chat' : 'Start voice chat'}>{speaking ? <Mic size={17}/> : voiceMode ? <MicOff size={17}/> : <Mic size={17}/>}</button><button disabled={busy || !sessionId || (!input.trim() && !attachedFiles.length)} aria-label="Send message"><ArrowUp size={18}/></button><small>Enter to send · Shift + Enter for a new line{voiceSupported ? (speaking ? ' · Tap the mic to interrupt and ask' : ' · Deepgram voice chat available') : ' · Voice recording is not supported in this browser'}{projectFiles.length > 0 ? ` · ${projectFiles.length} project file${projectFiles.length === 1 ? '' : 's'} available` : ''}</small></form>
    </section>
  </div>
}

export default function Mentor() {
  return <MentorErrorBoundary><MentorPage/></MentorErrorBoundary>
}
