import { useEffect, useState } from 'react'
import { UserPlus, Users, X } from 'lucide-react'
import { api, json } from '../services/api'

export default function ProjectTeam({ projectId, ownerId, currentUserId, role }) {
  const [team, setTeam] = useState({ students: [], faculty: [], canManage: false })
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function load() { try { setTeam(await api(`/projects/${projectId}/members`)) } catch (e) { setError(e.message) } }
  useEffect(() => { load() }, [projectId])
  async function add(event) {
    event.preventDefault(); setBusy(true); setError('')
    try { await api(`/projects/${projectId}/members`, json('POST', { email })); setEmail(''); await load() }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  async function remove(uid) {
    setBusy(true); setError('')
    try { await api(`/projects/${projectId}/members/${uid}`, { method: 'DELETE' }); await load() }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return <section className="form-card project-team-card">
    <div className="side-card-heading"><div><span className="eyebrow">PROJECT TEAM</span><h3><Users size={17}/> Students and faculty</h3></div><span className="count-badge">{team.students.length} students</span></div>
    {error && <div className="alert alert-error">{error}</div>}
    <div className="team-member-list">{team.students.map(student => <div className="detail-row" key={student.uid}><span className="student-avatar">{(student.name || 'S')[0].toUpperCase()}</span><div><b>{student.name}{student.isOwner ? ' · Team lead' : ''}</b><small>{student.email}</small></div>{team.canManage && !student.isOwner && <button className="icon-button" title={`Remove ${student.name}`} disabled={busy} onClick={() => remove(student.uid)}><X size={15}/></button>}</div>)}
      {team.faculty.map(person => <div className="detail-row" key={person.uid}><span className="student-avatar">{(person.name || 'F')[0].toUpperCase()}</span><div><b>{person.name} · Faculty</b><small>{person.email}</small></div></div>)}</div>
    {team.canManage && <form className="admin-assign project-team-add" onSubmit={add}><label className="field"><span>Add a student by account email</span><input type="email" required value={email} onChange={event => setEmail(event.target.value)} placeholder="student@college.edu"/></label><button className="button button-secondary" disabled={busy}><UserPlus size={15}/>{busy ? 'Saving…' : 'Add student'}</button></form>}
    <small className="muted">Project progress and files are shared with every team member. Only the team lead or an administrator can change membership.</small>
  </section>
}
