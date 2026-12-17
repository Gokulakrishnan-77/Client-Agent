import React, { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { apiFetch, getApiBase } from '../api'
import HackathonViews from '../components/HackathonViews'
import MemoryLensModal from '../components/MemoryLensModal'
import MemoryPanel from '../components/MemoryPanel'

const EXAMPLES = [
  'Check if there is a drug interaction between Telmisartan and Ibuprofen.',
  'Evaluate an HbA1c of 8.4% and fasting glucose of 178 mg/dL.',
  'What have you learned about my style?',
]

const DEMO_STEPS = [
  {
    caption: 'Step 1/4: Seeded 4 synthetic patients (Ramesh Kumar p001, Lakshmi Devi p002...). Asking without memory vs with memory.',
    action: 'compare',
    question: 'Give me a pre-visit summary for Ramesh Kumar (p001).',
  },
  {
    caption: 'Step 2/4: Asking with Hindsight memory ON — flags Metformin GI nausea & overdue HbA1c.',
    action: 'chat',
    question: 'What safety alerts and overdue tests does Ramesh Kumar (p001) have?',
  },
  {
    caption: 'Step 3/4: Doctor teaches a preference — retained in doctor bank and applied to Lakshmi Devi (p002).',
    action: 'chat',
    question: 'Summarize Lakshmi Devi (p002) and her calcium/thyroid timing issue.',
  },
  {
    caption: 'Step 4/4: Viewing Learning Curve & 15-Question Evaluation Scorecard.',
    action: 'learning',
  },
]

function sanitizeMarkdown(raw) {
  if (!raw) return ''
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
  const [activeTab, setActiveTab] = useState('chat') // chat | worklist | learning | scorecard | audit

  const [conversations, setConversations] = useState([])
  const [activeConvId, setActiveConvId] = useState(null)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [copiedIdx, setCopiedIdx] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)

  // Tier 1: Memory Panel & Memory Lens (closed by default on mobile)
  const [showMemoryPanel, setShowMemoryPanel] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 768 : true
  )
  const [registryPatients, setRegistryPatients] = useState([])
  const [activePatient, setActivePatient] = useState(null)
  const [panelData, setPanelData] = useState(null)
  const [recalledMemories, setRecalledMemories] = useState([])
  const [memoryStats, setMemoryStats] = useState(null)
  const [highlightedMemIdx, setHighlightedMemIdx] = useState(null)
  const [snapshotData, setSnapshotData] = useState(null)
  const [extractionBanner, setExtractionBanner] = useState(null)
  const [followups, setFollowups] = useState([])
  const [clarifyCandidates, setClarifyCandidates] = useState([])

  const [lensData, setLensData] = useState(null)
  const [lensLoading, setLensLoading] = useState(false)

  // Tier 2 & 4: Doctor learning, feedback, voice
  const [learnedData, setLearnedData] = useState(null)
  const [insightsLoading, setInsightsLoading] = useState(false)
  const [editingIdx, setEditingIdx] = useState(null)
  const [correctionInput, setCorrectionInput] = useState('')
  const [feedbackToast, setFeedbackToast] = useState('')
  const [listening, setListening] = useState(false)

  // Demo Mode
  const [demoStep, setDemoStep] = useState(-1)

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
      setConversations(await apiFetch('/api/conversations'))
    } catch {
      // ignore
    }
  }

  const loadRegistry = async () => {
    try {
      setRegistryPatients(await apiFetch('/api/registry/patients'))
    } catch {
      // ignore
    }
  }

  const refreshInsights = async (pid = null) => {
    setInsightsLoading(true)
    try {
      const q = pid ? `?patient_id=${pid}` : ''
      const data = await apiFetch(`/api/doctor/learned${q}`)
      setLearnedData(data)
    } catch {
      // ignore
    } finally {
      setInsightsLoading(false)
    }
  }

  const loadPatientContext = async (pid) => {
    if (!pid) {
      setSnapshotData(null)
      setPanelData(null)
      return
    }
    try {
      const [snap, mpanel] = await Promise.all([
        apiFetch(`/api/registry/patients/${pid}/snapshot`),
        apiFetch(`/api/registry/patients/${pid}/memory-panel`),
      ])
      setSnapshotData(snap)
      setPanelData(mpanel)
      if (snap.followups?.length) setFollowups(snap.followups)
    } catch {
      // ignore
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
      loadPatientContext(pid)
    } else {
      setSnapshotData(null)
      setPanelData(null)
    }
  }

  const selectConversation = async (id) => {
    setActiveTab('chat')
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
        loadPatientContext(conv.active_patient_id)
      } else {
        setActivePatient(null)
        setSnapshotData(null)
        setPanelData(null)
      }
    } catch {
      setMessages([])
    }
  }

  const handleNewChat = () => {
    setActiveTab('chat')
    setActiveConvId(null)
    setMessages([])
    setActivePatient(null)
    setSnapshotData(null)
    setPanelData(null)
    setRecalledMemories([])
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
    if (activePatient?.id) loadPatientContext(activePatient.id)
  }

  const handleCompareMemory = async (questionText) => {
    setLensLoading(true)
    setLensData(null)
    try {
      const data = await apiFetch('/api/chat/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: questionText,
          patient_id: activePatient?.id || null,
        }),
      })
      setLensData(data)
    } finally {
      setLensLoading(false)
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
      if (data.learned) setLearnedData(data.learned)
      setEditingIdx(null)
      setCorrectionInput('')
      setFeedbackToast('Saved to doctor memory!')
      setTimeout(() => setFeedbackToast(''), 2000)
    } catch {
      // ignore
    }
  }

  const handleVoiceInput = () => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SpeechRecognition) {
      setFeedbackToast('Voice input is not supported in this browser.')
      setTimeout(() => setFeedbackToast(''), 2500)
      return
    }
    const rec = new SpeechRecognition()
    rec.lang = 'en-IN'
    rec.interimResults = false
    setListening(true)
    rec.onresult = (event) => {
      const transcript = event.results[0][0].transcript
      setInput((prev) => (prev ? `${prev} ${transcript}` : transcript))
      setListening(false)
    }
    rec.onerror = () => setListening(false)
    rec.onend = () => setListening(false)
    rec.start()
  }

  const handleStartDemo = async () => {
    setFeedbackToast('Loading 4 synthetic demo patients into Hindsight...')
    const res = await apiFetch('/api/demo/seed', { method: 'POST' })
    setRegistryPatients(res.patients || [])
    await apiFetch('/api/metrics/replay-demo', { method: 'POST' })
    setDemoStep(0)
    setActiveTab('chat')
    setFeedbackToast('')
    const p1 = (res.patients || [])[0]
    if (p1) {
      setActivePatient(p1)
      loadPatientContext(p1.id)
    }
  }

  const handleRunDemoStep = async (stepIdx) => {
    const step = DEMO_STEPS[stepIdx]
    if (!step) {
      setDemoStep(-1)
      return
    }
    if (step.action === 'compare') {
      await handleCompareMemory(step.question)
    } else if (step.action === 'chat') {
      setActiveTab('chat')
      await sendMessage(step.question)
    } else if (step.action === 'learning') {
      setActiveTab('learning')
    }
    setDemoStep(stepIdx + 1 < DEMO_STEPS.length ? stepIdx + 1 : -1)
  }

  const handleResetDemo = async () => {
    await apiFetch('/api/demo/reset', { method: 'POST' })
    setDemoStep(-1)
    setRegistryPatients([])
    handleNewChat()
    setFeedbackToast('Demo reset.')
    setTimeout(() => setFeedbackToast(''), 2000)
  }

  const sendMessage = async (textToSend, overridePatientId = null) => {
    const trimmed = (textToSend ?? input).trim()
    if (!trimmed || streaming) return

    setActiveTab('chat')
    setInput('')
    setStreaming(true)
    setClarifyCandidates([])
    setFollowups([])

    const userMsg = { role: 'user', content: trimmed }
    const assistantPlaceholder = { role: 'assistant', content: '', question: trimmed }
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
              if (payload.recalled_memories) {
                setRecalledMemories(payload.recalled_memories)
              }
              if (payload.memory_stats) {
                setMemoryStats(payload.memory_stats)
              }
              if (payload.applied_preferences?.length) {
                setMessages((prev) => {
                  const updated = [...prev]
                  updated[updated.length - 1] = {
                    ...updated[updated.length - 1],
                    appliedPreferences: payload.applied_preferences,
                  }
                  return updated
                })
              }
              if (payload.active_patient) {
                setActivePatient(payload.active_patient)
                loadPatientContext(payload.active_patient.id)
              }
              if (payload.clarify_patients?.length) {
                setClarifyCandidates(payload.clarify_patients)
              }
              if (payload.followups?.length) {
                setFollowups(payload.followups)
              }
            }
          } catch {
            // ignore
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
          <button className="menu-btn" onClick={() => setSidebarOpen(false)}>✕</button>
        </div>

        <button className="new-chat-btn" onClick={handleNewChat}>+ New chat</button>

        <div className="nav-tabs">
          <button className={`nav-tab ${activeTab === 'chat' ? 'active' : ''}`} onClick={() => setActiveTab('chat')}>
            💬 Clinical Chat
          </button>
          <button className={`nav-tab ${activeTab === 'worklist' ? 'active' : ''}`} onClick={() => setActiveTab('worklist')}>
            📋 Today's Worklist
          </button>
          <button className={`nav-tab ${activeTab === 'learning' ? 'active' : ''}`} onClick={() => setActiveTab('learning')}>
            📈 Learning Curve
          </button>
          <button className={`nav-tab ${activeTab === 'scorecard' ? 'active' : ''}`} onClick={() => setActiveTab('scorecard')}>
            ✅ Eval Scorecard (15Q)
          </button>
          <button className={`nav-tab ${activeTab === 'audit' ? 'active' : ''}`} onClick={() => setActiveTab('audit')}>
            🛡️ Audit Log
          </button>
        </div>

        <div className="conv-list">
          {conversations.map((c) => (
            <div
              key={c.id}
              className={`conv-item ${c.id === activeConvId && activeTab === 'chat' ? 'active' : ''}`}
              onClick={() => selectConversation(c.id)}
              role="button"
              tabIndex={0}
            >
              <span className="conv-title">{c.title}</span>
              <button className="conv-del" onClick={(e) => handleDeleteConv(e, c.id)}>✕</button>
            </div>
          ))}
        </div>

        <div className="sidebar-footer">
          <div className="user-pill">
            <span className="user-name">{user?.name || 'Doctor'}</span>
            <span className="user-email">{user?.email || ''}</span>
          </div>
          <button className="logout-btn" onClick={onLogout}>Logout</button>
        </div>
      </aside>

      <main className="main-area">
        <div className="privacy-bar">
          <span>Demo uses synthetic data only. Suggestions are for doctor review.</span>
          <div style={{ display: 'flex', gap: 6 }}>
            <button className="undo-btn" onClick={handleStartDemo}>Demo Mode</button>
            <button className="undo-btn" onClick={handleResetDemo}>Reset Demo</button>
          </div>
        </div>

        {demoStep >= 0 && DEMO_STEPS[demoStep] && (
          <div className="demo-caption-bar">
            <span><strong>Guided Demo:</strong> {DEMO_STEPS[demoStep].caption}</span>
            <button className="send-btn" onClick={() => handleRunDemoStep(demoStep)}>
              Run Step {demoStep + 1}
            </button>
          </div>
        )}

        <div className="topbar-mobile">
          <button className="menu-btn" onClick={() => setSidebarOpen(true)}>☰</button>

          <div className="topbar-actions">
            <select
              className="patient-badge-select"
              value={activePatient?.id || ''}
              onChange={(e) => handleSelectActivePatient(e.target.value)}
            >
              <option value="">Active Patient: None</option>
              {registryPatients.map((p) => (
                <option key={p.id} value={p.id}>{p.name} ({p.id})</option>
              ))}
            </select>

            <button className="learned-btn" onClick={() => setShowMemoryPanel((v) => !v)}>
              {showMemoryPanel ? 'Hide Memory' : 'Memory'}
            </button>

            <span className="status-dot-pill">
              <span className={`status-dot ${healthError || health?.memory_mode === 'local_fallback' ? 'offline' : ''}`} />
              {healthError ? 'Memory offline' : health ? 'Memory connected' : 'Connecting...'}
            </span>
          </div>
        </div>

        {activeTab !== 'chat' ? (
          <HackathonViews
            tab={activeTab}
            onOpenPatientBrief={(p) => {
              setActiveTab('chat')
              handleSelectActivePatient(p.id)
              sendMessage(`Give me a 30-second pre-visit brief for ${p.name} (${p.id}).`, p.id)
            }}
          />
        ) : (
          <>
            <div className="messages-scroll">
              <div className="messages-inner">
                {snapshotData && (
                  <div className="snapshot-card">
                    <div className="snapshot-header">
                      <span>Proactive Patient Snapshot — {snapshotData.patient?.name}</span>
                      <button className="undo-btn" onClick={() => setSnapshotData(null)}>Hide</button>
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
                    <button className="undo-btn" onClick={handleUndoExtraction}>Undo</button>
                  </div>
                )}

                {feedbackToast && <div className="extraction-banner">{feedbackToast}</div>}

                {messages.length === 0 ? (
                  <div className="empty-state">
                    <h2>Welcome, {user?.name || 'Doctor'}</h2>
                    <p>
                      Paste a patient record, dictate findings, or click <strong>Demo Mode</strong> above for a guided 60-second walkthrough.
                    </p>
                    <div className="example-grid">
                      {EXAMPLES.map((ex, i) => (
                        <button key={i} className="example-card" onClick={() => sendMessage(ex)}>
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
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                              <span className="review-tag">For doctor review</span>
                              {m.appliedPreferences?.length > 0 && (
                                <span
                                  style={{ fontSize: '0.72rem', color: '#93c5fd', cursor: 'pointer' }}
                                  onClick={() => setHighlightedMemIdx(0)}
                                >
                                  Applied your earlier preference
                                </span>
                              )}
                            </div>

                            <ReactMarkdown remarkPlugins={[remarkGfm]}>
                              {sanitizeMarkdown(m.content)}
                            </ReactMarkdown>

                            <div className="feedback-row">
                              <button className="copy-btn" onClick={() => handleFeedback('up', m.content)}>👍</button>
                              <button className="copy-btn" onClick={() => handleFeedback('down', m.content)}>👎</button>
                              <button
                                className="copy-btn"
                                onClick={() => {
                                  setEditingIdx(editingIdx === idx ? null : idx)
                                  setCorrectionInput('')
                                }}
                              >
                                Correct this
                              </button>
                              <button
                                className="copy-btn"
                                onClick={() => handleCompareMemory(m.question || m.content.slice(0, 120))}
                              >
                                Compare with & without memory
                              </button>
                              <button className="copy-btn" onClick={() => handleCopy(idx, m.content)}>
                                {copiedIdx === idx ? 'Copied!' : 'Copy'}
                              </button>
                            </div>

                            {editingIdx === idx && (
                              <div className="edit-inline-box">
                                <input
                                  type="text"
                                  placeholder="Tell the agent how to answer better next time..."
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
                      <button key={i} className="chip-btn" onClick={() => sendMessage(f)}>{f}</button>
                    ))}
                  </div>
                )}

                <div ref={bottomRef} />
              </div>
            </div>

            <div className="input-bar-wrap">
              <div className="input-bar">
                <button
                  className={`mic-btn ${listening ? 'listening' : ''}`}
                  onClick={handleVoiceInput}
                  title="Voice input (Web Speech API)"
                  type="button"
                >
                  {listening ? '🔴' : '🎤'}
                </button>
                <textarea
                  rows={1}
                  placeholder="Paste a patient note, dictate findings, or ask a question..."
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
          </>
        )}
      </main>

      {showMemoryPanel && activeTab === 'chat' && (
        <MemoryPanel
          activePatient={activePatient}
          panelData={panelData}
          recalledMemories={recalledMemories}
          highlightedMemIdx={highlightedMemIdx}
          learnedData={learnedData}
          insightsLoading={insightsLoading}
          memoryStats={memoryStats}
          onRefreshInsights={() => refreshInsights(activePatient?.id || null)}
          onClose={() => setShowMemoryPanel(false)}
        />
      )}

      <MemoryLensModal
        data={lensData}
        loading={lensLoading}
        onClose={() => {
          setLensData(null)
          setLensLoading(false)
        }}
      />
    </div>
  )
}
