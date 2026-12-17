import React, { useEffect, useState } from 'react'
import { apiFetch } from './api'
import ChatPage from './pages/ChatPage'
import LoginPage from './pages/LoginPage'
import SignupPage from './pages/SignupPage'

export default function App() {
  const [route, setRoute] = useState(() => window.location.pathname)
  const [user, setUser] = useState(null)
  const [checkingAuth, setCheckingAuth] = useState(true)

  const navigate = (path) => {
    window.history.pushState({}, '', path)
    setRoute(path)
  }

  useEffect(() => {
    const onPop = () => setRoute(window.location.pathname)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    apiFetch('/api/auth/me')
      .then((data) => {
        setUser(data.user)
        setCheckingAuth(false)
      })
      .catch(() => {
        setUser(null)
        setCheckingAuth(false)
      })
  }, [])

  const handleAuthSuccess = (loggedUser) => {
    setUser(loggedUser)
    navigate('/')
  }

  const handleLogout = async () => {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' })
    } catch {
      // ignore
    }
    localStorage.removeItem('cca_token')
    setUser(null)
    navigate('/login')
  }

  if (checkingAuth) {
    return (
      <div className="auth-page">
        <div className="status-badge">Loading session...</div>
      </div>
    )
  }

  if (route === '/signup') {
    if (user) {
      navigate('/')
      return null
    }
    return <SignupPage onSuccess={handleAuthSuccess} onNavigate={navigate} />
  }

  if (route === '/login' || !user) {
    if (user) {
      navigate('/')
      return null
    }
    return <LoginPage onSuccess={handleAuthSuccess} onNavigate={navigate} />
  }

  return <ChatPage user={user} onLogout={handleLogout} />
}
