import React, { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { apiFetch, getApiBase } from '../api'

const EXAMPLES = [
  'Give me a pre-visit continuity summary for Ramesh Kulkarni (p001), including drug reactions and missed tests.',
  'Check Arvind Iyer (p003) for any conflicting notes or renal/NSAID risks.',
  'Summarize Sunita Deshmukh (p002) and her latest thyroid and glycemic status.',
]

export default function ChatPage({ user, onLogout }) {
  const [health, setHealth] = useState(null)
  const [healthError, setHealthError] = useState(false)
  const [conversations, setConversations] = useState([])
  const [activeConvId, setActiveConvId] = useState(null)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [copiedIdx, setCopiedIdx] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)

  const bottomRef = useRef(null)

  useEffect(() => {
    apiFetch('/api/health')
      .then((d) => {
        setHealth(d)
        setHealthError(false)
      })
      .catch(() => setHealthError(true))

    loadConversations()
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streaming])

  const loadConversations = async () => {
    try {
      const list = await apiFetch('/api/conversations')
      setConversations(list)
    } catch {
      // ignore initial empty load
    }
  }

  const selectConversation = async (id) => {
    setActiveConvId(id)
    setSidebarOpen(false)
    try {
      const conv = await apiFetch(`/api/conversations/${id}`)
      setMessages(conv.messages || [])
    } catch {
      setMessages([])
    }
  }

  const handleNewChat = () => {
    setActiveConvId(null)
    setMessages([])
    setSidebarOpen(false)
  }

  const handleDeleteConv = async (e, id) => {
    e.stopPropagation()
    await apiFetch(`/api/conversations/${id}`, { method: 'DELETE' })
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (activeConvId === id) {
      setActiveConvId(null)
      setMessages([])
    }
  }

  const sendMessage = async (textToSend) => {
    const trimmed = (textToSend ?? input).trim()
    if (!trimmed || streaming) return

    setInput('')
    setStreaming(true)

    const userMsg = { role: 'user', content: trimmed }
    const assistantPlaceholder = { role: 'assistant', content: '' }
    setMessages((prev) => [...prev, userMsg, assistantPlaceholder])

    try {
      const token = localStorage.getItem('cca_token')
      const headers = { 'Content-Type': 'application/json' }
      if (token) headers['Authorization'] = `Bearer ${token}`

      const resp = await fetch(`${getApiBase()}/api/chat/stream`, {
        method: 'POST',
        headers,
        credentials: 'include',
        body: JSON.stringify({
          conversation_id: activeConvId,
          message: trimmed,
        }),
      })

      if (!resp.ok || !resp.body) {
        throw new Error(`Server error (${resp.status})`)
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const payload = JSON.parse(line.slice(6))
            if (payload.token) {
              setMessages((prev) => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                updated[updated.length - 1] = {
                  ...last,
                  content: (last.content || '') + payload.token,
                }
                return updated
              })
            }
            if (payload.done && payload.conversation_id) {
              setActiveConvId(payload.conversation_id)
              loadConversations()
            }
          } catch {
            // ignore malformed SSE chunk
          }
        }
      }
    } catch (err) {
      setMessages((prev) => {
        const updated = [...prev]
        updated[updated.length - 1] = {
          role: 'assistant',
          content: `**Connection Error:** ${err.message}. Verify your backend URL (\`VITE_API_URL\`) is reachable.`,
        }
        return updated
      })
    } finally {
      setStreaming(false)
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  const handleCopy = (idx, text) => {
    navigator.clipboard.writeText(text)
    setCopiedIdx(idx)
    setTimeout(() => setCopiedIdx(null), 1500)
  }

  return (
    <div className="chat-shell">
      {/* Left Sidebar */}
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="sidebar-header">
          <span className="brand">Clinic Continuity</span>
          <button
            className="menu-btn"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close sidebar"
          >
            ✕
          </button>
        </div>

        <button className="new-chat-btn" onClick={handleNewChat}>
          + New chat
        </button>

        <div className="conv-list">
          {conversations.map((c) => (
            <div
              key={c.id}
              className={`conv-item ${c.id === activeConvId ? 'active' : ''}`}
              onClick={() => selectConversation(c.id)}
              role="button"
              tabIndex={0}
            >
              <span className="conv-title">{c.title}</span>
              <button
                className="conv-del"
                title="Delete conversation"
                onClick={(e) => handleDeleteConv(e, c.id)}
              >
                ✕
              </button>
            </div>
          ))}
        </div>

        <div className="sidebar-footer">
          <div className="user-pill">
            <span className="user-name">{user?.name || 'Doctor'}</span>
            <span className="user-email">{user?.email || ''}</span>
          </div>
          <button className="logout-btn" onClick={onLogout}>
            Logout
          </button>
        </div>
      </aside>

      {/* Main Chat Area */}
      <main className="main-area">
        <div className="topbar-mobile">
          <button className="menu-btn" onClick={() => setSidebarOpen(true)}>
            ☰ Chats
          </button>
          <span style={{ fontWeight: 700, fontSize: '0.92rem' }}>
            Clinic Continuity Assistant
          </span>
          <span className={`status-badge ${healthError ? 'error' : ''}`}>
            {healthError
              ? 'Backend unreachable'
              : health
              ? `Hindsight: ${health.memory_mode}`
              : 'Connecting...'}
          </span>
        </div>

        <div className="messages-scroll">
          <div className="messages-inner">
            {messages.length === 0 ? (
              <div className="empty-state">
                <h2>Welcome, {user?.name || 'Doctor'}</h2>
                <p>
                  Ask about any patient’s longitudinal history, drug reactions, missed tests, or clinical guidelines.
                </p>
                <div className="example-grid">
                  {EXAMPLES.map((ex, i) => (
                    <button
                      key={i}
                      className="example-card"
                      onClick={() => sendMessage(ex)}
                    >
                      {ex}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m, idx) => (
                <div key={idx} className={`msg-row ${m.role}`}>
                  <div className={`bubble ${m.role}`}>
                    {m.role === 'user' ? (
                      m.content
                    ) : m.content ? (
                      <>
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>
                          {m.content}
                        </ReactMarkdown>
                        <div className="copy-row">
                          <button
                            className="copy-btn"
                            onClick={() => handleCopy(idx, m.content)}
                          >
                            {copiedIdx === idx ? 'Copied!' : 'Copy'}
                          </button>
                        </div>
                      </>
                    ) : (
                      <span className="thinking-dots">Thinking & recalling Hindsight memory...</span>
                    )}
                  </div>
                </div>
              ))
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        <div className="input-bar-wrap">
          <div className="input-bar">
            <textarea
              rows={1}
              placeholder="Ask about a patient (e.g., Ramesh Kulkarni, p001) — Enter to send, Shift+Enter for new line"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={streaming}
            />
            <button
              className="send-btn"
              onClick={() => sendMessage()}
              disabled={streaming || !input.trim()}
            >
              {streaming ? '...' : 'Send'}
            </button>
          </div>
        </div>
      </main>
    </div>
  )
}
