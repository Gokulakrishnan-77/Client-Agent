import React, { useEffect, useState } from 'react'

export default function App() {
  const [health, setHealth] = useState(null)
  const [patients, setPatients] = useState([])
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState('p001')
  const [patientDetail, setPatientDetail] = useState(null)

  const [memoryOn, setMemoryOn] = useState(true)
  const [briefData, setBriefData] = useState(null)
  const [loadingBrief, setLoadingBrief] = useState(false)

  // Consultation note editor state
  const [findings, setFindings] = useState('')
  const [proposedMeds, setProposedMeds] = useState('')
  const [draftResult, setDraftResult] = useState(null)
  const [editedNote, setEditedNote] = useState('')
  const [drafting, setDrafting] = useState(false)

  // Doctor correction feedback state
  const [showCorrectionBox, setShowCorrectionBox] = useState(false)
  const [correctionText, setCorrectionText] = useState('')
  const [statusMessage, setStatusMessage] = useState('')

  useEffect(() => {
    fetch('/api/health').then((r) => r.json()).then(setHealth).catch(() => {})
    fetch('/api/patients')
      .then((r) => r.json())
      .then((list) => {
        setPatients(list)
        if (list.length > 0 && !list.find((p) => p.id === selectedId)) {
          setSelectedId(list[0].id)
        }
      })
  }, [])

  useEffect(() => {
    if (!selectedId) return
    setStatusMessage('')
    setDraftResult(null)
    setShowCorrectionBox(false)
    fetch(`/api/patients/${selectedId}`)
      .then((r) => r.json())
      .then(setPatientDetail)
  }, [selectedId])

  useEffect(() => {
    if (!selectedId) return
    setLoadingBrief(true)
    fetch(`/api/patients/${selectedId}/brief?memory_on=${memoryOn}`)
      .then((r) => r.json())
      .then((data) => {
        setBriefData(data)
        setLoadingBrief(false)
      })
      .catch(() => setLoadingBrief(false))
  }, [selectedId, memoryOn])

  const handleDraftNote = async () => {
    if (!findings.trim()) return
    setDrafting(true)
    setStatusMessage('')
    const medsList = proposedMeds
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    try {
      const resp = await fetch(`/api/patients/${selectedId}/draft-note`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          findings,
          proposed_meds: medsList,
          memory_on: memoryOn,
        }),
      })
      const data = await resp.json()
      setDraftResult(data)
      setEditedNote(data.draft_note || '')
    } finally {
      setDrafting(false)
    }
  }

  const handleAcceptNote = async () => {
    const today = new Date().toISOString().slice(0, 10)
    const medsList = proposedMeds
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    await fetch(`/api/patients/${selectedId}/retain-visit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        visit_date: today,
        complaints: [findings],
        medicines: medsList,
        notes: editedNote,
      }),
    })
    setStatusMessage(`Visit retained into Hindsight bank patient-${selectedId}.`)
    const updated = await fetch(`/api/patients/${selectedId}`).then((r) => r.json())
    setPatientDetail(updated)
  }

  const handleSaveCorrection = async () => {
    if (!correctionText.trim()) return
    await fetch('/api/doctor/correction', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        original_suggestion: draftResult?.draft_note?.slice(0, 240) || findings,
        corrected_text: correctionText,
        context_note: `${patientDetail?.name || selectedId}: ${findings}`,
      }),
    })
    setShowCorrectionBox(false)
    setCorrectionText('')
    setStatusMessage('Correction retained in doctor bank (doctor-dr-sharma). Next similar case will apply it!')
    // Refresh brief so doctor_memories panel updates
    const refreshed = await fetch(`/api/patients/${selectedId}/brief?memory_on=${memoryOn}`).then((r) => r.json())
    setBriefData(refreshed)
  }

  const filteredPatients = patients.filter(
    (p) =>
      p.name.toLowerCase().includes(search.toLowerCase()) ||
      p.conditions.join(' ').toLowerCase().includes(search.toLowerCase())
  )

  return (
    <div>
      <header className="topbar">
        <div className="topbar-title">
          <h1>Clinic Continuity Agent</h1>
          <span className="badge badge-memory">
            Hindsight: {health?.memory_mode || 'loading...'}
          </span>
        </div>
        <div className="toggle-wrap">
          <span style={{ fontSize: '0.82rem', color: '#cbd5e1' }}>Longitudinal Memory:</span>
          <button
            className={`toggle-btn ${memoryOn ? 'on' : 'off'}`}
            onClick={() => setMemoryOn((v) => !v)}
          >
            Memory {memoryOn ? 'ON' : 'OFF'}
          </button>
        </div>
      </header>

      <main className="layout">
        {/* LEFT: Patient List */}
        <section className="panel">
          <h2>Patients ({filteredPatients.length})</h2>
          <input
            className="search-input"
            type="text"
            placeholder="Search name or condition..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <div className="patient-list">
            {filteredPatients.map((p) => (
              <button
                key={p.id}
                className={`patient-item ${p.id === selectedId ? 'active' : ''}`}
                onClick={() => setSelectedId(p.id)}
              >
                <div className="patient-name">{p.name}</div>
                <div className="patient-meta">
                  {p.age}y {p.gender} • {p.language_preference} • {p.visit_count} visits
                </div>
                <div className="patient-meta">{p.conditions.join(', ')}</div>
              </button>
            ))}
          </div>
        </section>

        {/* CENTER: Pre-Visit Brief, Gaps, Timeline, Note Editor */}
        <section className="center-stack">
          <div className="panel">
            <h2>
              <span>30-Second Pre-Visit Brief</span>
              <span className={`badge ${memoryOn ? 'badge-memory' : 'badge-off'}`}>
                {memoryOn ? 'Memory ON' : 'Memory OFF (Generic)'}
              </span>
            </h2>
            {loadingBrief ? (
              <div className="brief-box">Recalling Hindsight memories and checking tools...</div>
            ) : (
              <div className="brief-box">{briefData?.brief || 'Select a patient.'}</div>
            )}

            {briefData?.gap_flags?.length > 0 && (
              <div className="flags-grid">
                {briefData.gap_flags.map((flag, i) => (
                  <div
                    key={i}
                    className={`flag-card ${flag.severity === 'high' ? 'flag-high' : 'flag-medium'}`}
                  >
                    <strong>{flag.title}:</strong> {flag.detail}
                    <div className="flag-source">Source: {flag.source}</div>
                  </div>
                ))}
              </div>
            )}

            {briefData?.tool_results?.length > 0 && (
              <div className="flags-grid">
                {briefData.tool_results.map((t, i) => (
                  <div key={i} className="flag-card flag-high">
                    <strong>Tool Check ({t.severity || 'alert'}):</strong> {t.description || t.notes}
                    <div className="flag-source">Source: {t.source}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Note Editor */}
          <div className="panel">
            <h2>Consultation Note Editor</h2>
            <textarea
              rows={3}
              placeholder="Enter today's clinical findings (e.g., 'Patient reports persistent nausea, HbA1c still pending')..."
              value={findings}
              onChange={(e) => setFindings(e.target.value)}
            />
            <input
              type="text"
              style={{ marginTop: 8 }}
              placeholder="Proposed medications (comma-separated, e.g. 'Sitagliptin 50mg OD, Ibuprofen 400mg')"
              value={proposedMeds}
              onChange={(e) => setProposedMeds(e.target.value)}
            />
            <div className="btn-row">
              <button className="btn btn-primary" onClick={handleDraftNote} disabled={drafting}>
                {drafting ? 'Drafting...' : 'Draft Note'}
              </button>
            </div>

            {draftResult && (
              <div style={{ marginTop: 12 }}>
                <div style={{ fontSize: '0.78rem', color: '#5b6b84', marginBottom: 4 }}>
                  Model: {draftResult.model} • Applied Doctor Preferences: {draftResult.applied_style_count}
                </div>
                <textarea
                  rows={8}
                  value={editedNote}
                  onChange={(e) => setEditedNote(e.target.value)}
                />
                <div className="btn-row">
                  <button className="btn btn-success" onClick={handleAcceptNote}>
                    Accept & Retain Visit
                  </button>
                  <button
                    className="btn btn-warn"
                    onClick={() => setShowCorrectionBox((v) => !v)}
                  >
                    Edit / Teach Agent
                  </button>
                </div>
              </div>
            )}

            {showCorrectionBox && (
              <div style={{ marginTop: 10, padding: 10, background: '#fffbeb', borderRadius: 8, border: '1px solid #fde68a' }}>
                <div style={{ fontSize: '0.82rem', fontWeight: 700, marginBottom: 6 }}>
                  Retain Doctor Correction in Hindsight (`doctor-dr-sharma`)
                </div>
                <textarea
                  rows={2}
                  placeholder="Write the rule/preference the agent should apply next time (e.g., 'Avoid Metformin IR in GI-intolerant diabetics; prefer Sitagliptin 50mg OD')"
                  value={correctionText}
                  onChange={(e) => setCorrectionText(e.target.value)}
                />
                <div className="btn-row">
                  <button className="btn btn-primary" onClick={handleSaveCorrection}>
                    Save Correction to Memory
                  </button>
                </div>
              </div>
            )}

            {statusMessage && <div className="status-banner">{statusMessage}</div>}
          </div>

          {/* Visit Timeline */}
          <div className="panel">
            <h2>Visit Timeline — {patientDetail?.name}</h2>
            <div className="timeline">
              {(patientDetail?.visits || [])
                .slice()
                .reverse()
                .map((v, idx) => (
                  <div key={idx} className="visit-card">
                    <div className="visit-date">{v.visit_date}</div>
                    <div><strong>Diagnosis:</strong> {v.diagnosis || '—'}</div>
                    <div><strong>Complaints:</strong> {(v.complaints || []).join(', ') || '—'}</div>
                    <div><strong>Medicines:</strong> {(v.medicines || []).join(', ') || '—'}</div>
                    {v.reactions?.length > 0 && (
                      <div style={{ color: '#b91c1c' }}>
                        <strong>Reactions:</strong> {v.reactions.join(', ')}
                      </div>
                    )}
                    {v.notes && <div style={{ color: '#475569', marginTop: 3 }}>{v.notes}</div>}
                  </div>
                ))}
            </div>
          </div>
        </section>

        {/* RIGHT: What the Agent Remembers */}
        <aside className="panel">
          <h2>
            <span>What the Agent Remembers</span>
            <span className="badge badge-memory">
              {memoryOn ? `${briefData?.recalled_memories?.length || 0} recalled` : 'OFF'}
            </span>
          </h2>

          {!memoryOn ? (
            <div className="brief-box">
              Longitudinal memory is <strong>OFF</strong>. No memories were recalled from{' '}
              <code>patient-{selectedId}</code> or <code>doctor-dr-sharma</code>.
            </div>
          ) : (
            <>
              <div style={{ fontSize: '0.78rem', fontWeight: 700, color: '#5b6b84', marginBottom: 6 }}>
                Patient Bank (<code>patient-{selectedId}</code>)
              </div>
              {(briefData?.recalled_memories || []).length === 0 ? (
                <div className="brief-box">No patient memories recalled.</div>
              ) : (
                briefData.recalled_memories.map((m, i) => (
                  <div key={i} className="memory-card">
                    <div className="memory-src">
                      Source: {m.source} • Type: {m.type}
                    </div>
                    <div style={{ whiteSpace: 'pre-wrap' }}>{m.text}</div>
                  </div>
                ))
              )}

              <div style={{ fontSize: '0.78rem', fontWeight: 700, color: '#5b6b84', margin: '12px 0 6px' }}>
                Doctor Preferences Bank (<code>doctor-dr-sharma</code>)
              </div>
              {(briefData?.doctor_memories || []).length === 0 ? (
                <div className="brief-box">No doctor corrections retained yet.</div>
              ) : (
                briefData.doctor_memories.map((m, i) => (
                  <div key={i} className="memory-card">
                    <div className="memory-src">Source: {m.source}</div>
                    <div style={{ whiteSpace: 'pre-wrap' }}>{m.text}</div>
                  </div>
                ))
              )}
            </>
          )}
        </aside>
      </main>
    </div>
  )
}
