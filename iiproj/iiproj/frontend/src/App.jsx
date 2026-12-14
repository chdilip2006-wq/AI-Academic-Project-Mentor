import { Navigate, Route, Routes, useParams } from 'react-router-dom'
import ProtectedRoute from './routes/ProtectedRoute'
import AppLayout from './layouts/AppLayout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Profile from './pages/Profile'
import NewProject from './pages/NewProject'
import Project from './pages/Project'
import Mentor from './pages/Mentor'
import CheckIn from './pages/CheckIn'
import Documents from './pages/Documents'
import Faculty from './pages/Faculty'
import Admin from './pages/Admin'
import FacultyProject from './pages/FacultyProject'
import Progress from './pages/Progress'
import Risks from './pages/Risks'
import SkillAssessment from './pages/SkillAssessment'
import { useAuth } from './contexts/AuthContext'

// The old plan-adjustment page now lives inside the progress roadmap; keep old links working.
function AdjustRedirect() {
  const { id } = useParams()
  return <Navigate to={`/projects/${id}/progress?adjust=1`} replace />
}
function Home() {
  const { user } = useAuth()
  if (user?.role === 'faculty') return <Faculty />
  if (user?.role === 'admin') return <Admin />
  return <Dashboard />
}
export default function App() {
  return <Routes><Route path="/login" element={<Login />} /><Route path="/" element={<ProtectedRoute><AppLayout /></ProtectedRoute>}><Route index element={<Home />} /><Route path="skill-assessment" element={<ProtectedRoute roles={['student']}><SkillAssessment /></ProtectedRoute>} /><Route path="profile" element={<Profile />} /><Route path="projects/new" element={<NewProject />} /><Route path="projects/:id" element={<Project />} /><Route path="projects/:id/mentor" element={<Mentor />} /><Route path="projects/:id/check-in" element={<ProtectedRoute roles={['student']}><CheckIn /></ProtectedRoute>} /><Route path="projects/:id/risks" element={<Risks />} /><Route path="projects/:id/documents" element={<Documents />} /><Route path="projects/:id/progress" element={<ProtectedRoute roles={['student']}><Progress /></ProtectedRoute>} /><Route path="projects/:id/adjust-plan" element={<AdjustRedirect />} /><Route path="faculty" element={<ProtectedRoute roles={['faculty','admin']}><Faculty /></ProtectedRoute>} /><Route path="faculty/projects/:id" element={<ProtectedRoute roles={['faculty','admin']}><FacultyProject /></ProtectedRoute>} /><Route path="admin" element={<ProtectedRoute roles={['admin']}><Admin /></ProtectedRoute>} /><Route path="*" element={<Navigate to="/" replace />} /></Route></Routes>
}
