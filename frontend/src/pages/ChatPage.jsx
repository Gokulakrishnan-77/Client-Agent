import React, { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { apiFetch, getApiBase } from '../api'

const EXAMPLES = [
  'Check if there is a drug interaction between Telmisartan and Ibuprofen.',
  'Evaluate an HbA1c of 8.4% and fasting glucose of 178 mg/dL.',
  'What have you learned about my style?',
]

function sanitizeMarkdown(raw) {
  if (!raw) return ''
  // Convert <br> inside GFM table rows into '; ' so tables don't break, and elsewhere into newlines
  return raw
    .split('\n')
    .map((line) => {
      if (line.trim().startsWith('|')) {
        return line.replace(/<br\s*\/?>/gi, '; ')
      }
      return line.replace(/<br\s*\/?>/gi, '  \n')
    })
    .join('\n')
}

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

  // Patient resolution & proactive snapshot
  const [registryPatients, setRegistryPatients] = useState([])
  const [activePatient, setActivePatient] = useState(null)
  const [snapshotData, setSnapshotData] = useState(null)
  const [extractionBanner, setExtractionBanner] = useState(null)
  const [followups, setFollowups] = useState([])
  const [clarifyCandidates, setClarifyCandidates] = useState([])

  // Doctor learning & feedback
  const [showLearned, setShowLearned] = useState(false)
  const [learnedText, setLearnedText] = useState('')
  const [editingIdx, setEditingIdx] = useState(null)
  const [correctionInput, setCorrectionInput] = useState('')
  const [feedbackToast, setFeedbackToast] = useState('')

  const bottomRef = useRef(null)

  useEffect(() => {
    apiFetch('/api/health')
      .then((d) => {
        setHealth(d)
        setHealthError(false)
      })
      .catch(() => setHealthError(true))

    loadConversations()
    loadRegistry()
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streaming, snapshotData])

  const loadConversations = async () => {
    try {
      const list = await apiFetch('/api/conversations')
      setConversations(list)
    } catch {
      // ignore
    }
  }

  const loadRegistry = async () => {
    try {
      const list = await apiFetch('/api/registry/patients')
      setRegistryPatients(list)
    } catch {
      // ignore
    }
  }

  const loadPatientSnapshot = async (pid) => {
    if (!pid) {
      setSnapshotData(null)
      return
    }
    try {
      const data = await apiFetch(`/api/registry/patients/${pid}/snapshot`)
      setSnapshotData(data)
      if (data.followups?.length) setFollowups(data.followups)
    } catch {
      setSnapshotData(null)
    }
  }

  const handleSelectActivePatient = async (pid) => {
    const found = registryPatients.find((p) => p.id === pid) || null
    setActivePatient(found)
    setClarifyCandidates([])
    if (activeConvId) {
      await apiFetch(`/api/conversations/${activeConvId}/active-patient`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient_id: pid || null }),
      }).catch(() => {})
    }
    if (pid) {
      loadPatientSnapshot(pid)
    } else {
      setSnapshotData(null)
    }
  }

  const selectConversation = async (id) => {
    setActiveConvId(id)
    setSidebarOpen(false)
    setClarifyCandidates([])
    setExtractionBanner(null)
    try {
      const conv = await apiFetch(`/api/conversations/${id}`)
      setMessages(conv.messages || [])
      if (conv.active_patient_id) {
        const found = registryPatients.find((p) => p.id === conv.active_patient_id)
        setActivePatient(found || { id: conv.active_patient_id, name: conv.active_patient_id })
        loadPatientSnapshot(conv.active_patient_id)
      } else {
        setActivePatient(null)
        setSnapshotData(null)
      }
    } catch {
      setMessages([])
    }
  }

  const handleNewChat = () => {
    setActiveConvId(null)
    setMessages([])
    setActivePatient(null)
    setSnapshotData(null)
    setExtractionBanner(null)
    setFollowups([])
    setClarifyCandidates([])
    setSidebarOpen(false)
  }

  const handleDeleteConv = async (e, id) => {
    e.stopPropagation()
    await apiFetch(`/api/conversations/${id}`, { method: 'DELETE' })
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (activeConvId === id) handleNewChat()
  }

  const handleUndoExtraction = async () => {
    if (!extractionBanner?.undo_token) return
    await apiFetch('/api/extraction/undo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ undo_token: extractionBanner.undo_token }),
    })
    setExtractionBanner(null)
    loadRegistry()
    if (activePatient?.id) loadPatientSnapshot(activePatient.id)
  }

  const handleToggleLearned = async () => {
    const next = !showLearned
    setShowLearned(next)
    if (next) {
      try {
        const data = await apiFetch('/api/doctor/learned')
        setLearnedText(data.text || 'No preferences learned yet.')
      } catch {
        setLearnedText('Could not load learned preferences.')
      }
    }
  }

  const handleFeedback = async (rating, msgContent, customCorrection = '') => {
    try {
      const data = await apiFetch('/api/doctor/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          rating,
          message_content: msgContent,
          correction_text: customCorrection,
          context_note: activePatient ? `${activePatient.name} (${activePatient.id})` : '',
        }),
      })
      if (data.learned?.text) setLearnedText(data.learned.text)
      setEditingIdx(null)
      setCorrectionInput('')
      setFeedbackToast('Saved to doctor memory!')
      setTimeout(() => setFeedbackToast(''), 2000)
    } catch {
      // ignore
    }
  }

  const sendMessage = async (textToSend, overridePatientId = null) => {
    const trimmed = (textToSend ?? input).trim()
    if (!trimmed || streaming) return

    setInput('')
    setStreaming(true)
    setClarifyCandidates([])
    setFollowups([])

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
          active_patient_id: overridePatientId || activePatient?.id || null,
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
            if (payload.extraction) {
              setExtractionBanner(payload.extraction)
              loadRegistry()
            }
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
            if (payload.done) {
              if (payload.conversation_id) {
                setActiveConvId(payload.conversation_id)
                loadConversations()
              }
              if (payload.active_patient) {
                setActivePatient(payload.active_patient)
                loadPatientSnapshot(payload.active_patient.id)
              }
              if (payload.clarify_patients?.length) {
                setClarifyCandidates(payload.clarify_patients)
              }
              if (payload.followups?.length) {
                setFollowups(payload.followups)
              }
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

      <main className="main-area">
        <div className="topbar-mobile">
          <button className="menu-btn" onClick={() => setSidebarOpen(true)}>
            ☰ Chats
          </button>

          <div className="topbar-actions">
            <select
              className="patient-badge-select"
              value={activePatient?.id || ''}
              onChange={(e) => handleSelectActivePatient(e.target.value)}
              title="Active Patient"
            >
              <option value="">Active Patient: None</option>
              {registryPatients.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.id})
                </option>
              ))}
            </select>

            <button className="learned-btn" onClick={handleToggleLearned}>
              What I've learned
            </button>

            <span className={`status-badge ${healthError ? 'error' : ''}`}>
              {healthError
                ? 'Backend unreachable'
                : health
                ? `Hindsight: ${health.memory_mode}`
                : 'Connecting...'}
            </span>
          </div>
        </div>

        <div className="messages-scroll">
          <div className="messages-inner">
            {showLearned && (
              <div className="snapshot-card">
                <div className="snapshot-header">
                  <span>What I've Learned About Your Style (Hindsight Reflect)</span>
                  <button className="undo-btn" onClick={() => setShowLearned(false)}>
                    Close
                  </button>
                </div>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {sanitizeMarkdown(learnedText)}
                </ReactMarkdown>
              </div>
            )}

            {snapshotData && (
              <div className="snapshot-card">
                <div className="snapshot-header">
                  <span>Proactive Patient Snapshot — {snapshotData.patient?.name}</span>
                  <button className="undo-btn" onClick={() => setSnapshotData(null)}>
                    Hide
                  </button>
                </div>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {sanitizeMarkdown(snapshotData.snapshot)}
                </ReactMarkdown>
              </div>
            )}

            {extractionBanner && (
              <div className="extraction-banner">
                <div>
                  <strong>
                    Saved: {extractionBanner.saved_count} new fact
                    {extractionBanner.saved_count === 1 ? '' : 's'} for {extractionBanner.patient_name}
                  </strong>
                  {extractionBanner.impacts?.length > 0 && (
                    <div style={{ fontSize: '0.78rem', color: '#bfdbfe', marginTop: 2 }}>
                      {extractionBanner.impacts.join(' • ')}
                    </div>
                  )}
                </div>
                <button className="undo-btn" onClick={handleUndoExtraction}>
                  Undo
                </button>
              </div>
            )}

            {feedbackToast && <div className="extraction-banner">{feedbackToast}</div>}

            {messages.length === 0 ? (
              <div className="empty-state">
                <h2>Welcome, {user?.name || 'Doctor'}</h2>
                <p>
                  Paste a patient record, enter clinical notes, or ask a question. I will automatically extract facts, track overdue items, and learn your style.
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
                          {sanitizeMarkdown(m.content)}
                        </ReactMarkdown>

                        <div className="feedback-row">
                          <button
                            className="copy-btn"
                            onClick={() => handleFeedback('up', m.content)}
                            title="Helpful"
                          >
                            👍
                          </button>
                          <button
                            className="copy-btn"
                            onClick={() => handleFeedback('down', m.content)}
                            title="Not helpful"
                          >
                            👎
                          </button>
                          <button
                            className="copy-btn"
                            onClick={() => {
                              setEditingIdx(editingIdx === idx ? null : idx)
                              setCorrectionInput('')
                            }}
                          >
                            Edit / correct
                          </button>
                          <button
                            className="copy-btn"
                            onClick={() => handleCopy(idx, m.content)}
                          >
                            {copiedIdx === idx ? 'Copied!' : 'Copy'}
                          </button>
                        </div>

                        {editingIdx === idx && (
                          <div className="edit-inline-box">
                            <input
                              type="text"
                              placeholder="Tell the agent how to answer or format better next time..."
                              value={correctionInput}
                              onChange={(e) => setCorrectionInput(e.target.value)}
                            />
                            <button
                              className="undo-btn"
                              onClick={() => handleFeedback('edit', m.content, correctionInput)}
                            >
                              Save
                            </button>
                          </div>
                        )}
                      </>
                    ) : (
                      <span className="thinking-dots">Thinking & recalling Hindsight memory...</span>
                    )}
                  </div>
                </div>
              ))
            )}

            {clarifyCandidates.length > 0 && (
              <div className="chip-row">
                {clarifyCandidates.map((p) => (
                  <button
                    key={p.id}
                    className="chip-btn"
                    onClick={() => {
                      const lastUser = [...messages].reverse().find((m) => m.role === 'user')
                      handleSelectActivePatient(p.id)
                      if (lastUser) sendMessage(lastUser.content, p.id)
                    }}
                  >
                    {p.name} ({p.id})
                  </button>
                ))}
              </div>
            )}

            {!streaming && followups.length > 0 && messages.length > 0 && (
              <div className="chip-row">
                {followups.map((f, i) => (
                  <button key={i} className="chip-btn" onClick={() => sendMessage(f)}>
                    {f}
                  </button>
                ))}
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        <div className="input-bar-wrap">
          <div className="input-bar">
            <textarea
              rows={1}
              placeholder="Paste a patient note, ask a question, or mention a patient (e.g., 'patient 1')..."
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
