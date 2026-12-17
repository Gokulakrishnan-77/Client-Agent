import React, { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { apiFetch } from '../api'

export default function MemoryPanel({
  activePatient,
  panelData,
  recalledMemories,
  highlightedMemIdx,
  learnedData,
  onRefreshInsights,
  onClose,
}) {
  const [waLang, setWaLang] = useState('Telugu')
  const [waMessage, setWaMessage] = useState('')
  const [waLoading, setWaLoading] = useState(false)

  const patient = panelData?.patient || activePatient
  const memories = recalledMemories?.length ? recalledMemories : panelData?.recalled_memories || []

  const handleDraftPatientMsg = async () => {
    if (!patient?.id) return
    setWaLoading(true)
    try {
      const res = await apiFetch(`/api/registry/patients/${patient.id}/patient-message`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ language: waLang }),
      })
      setWaMessage(res.message)
    } finally {
      setWaLoading(false)
    }
  }

  const handleExportPdf = () => {
    if (!patient) return
    const w = window.open('', '_blank', 'width=800,height=700')
    if (!w) return
    w.document.write(`
      <html><head><title>Patient Summary - ${patient.name}</title>
      <style>body{font-family:sans-serif;padding:24px;color:#111}h1{border-bottom:2px solid #1d4ed8;padding-bottom:6px}ul{line-height:1.6}</style>
      </head><body>
      <h1>Clinic Continuity Summary (Synthetic Demo Data)</h1>
      <p><strong>Patient:</strong> ${patient.name} (${patient.id}) | ${patient.age || ''}y ${patient.sex || ''}</p>
      <p><strong>Conditions:</strong> ${(patient.conditions || []).join(', ') || 'None'}</p>
      <p><strong>Allergies / Reactions:</strong> ${(patient.allergies || []).join(', ') || 'None'}</p>
      <h3>Medicines</h3><ul>${(patient.medicines || []).map((m) => `<li>${m.name} ${m.dose || ''} (${m.status || 'active'}) ${m.reason ? '- ' + m.reason : ''}</li>`).join('')}</ul>
      <h3>Pending Items</h3><ul>${(patient.pending_items || []).map((p) => `<li>${p.item} (due: ${p.due_date || 'unspecified'}, ${p.status})</li>`).join('')}</ul>
      <h3>Visits</h3><ul>${(patient.visits || []).map((v) => `<li><strong>${v.date}:</strong> ${v.findings || ''} | ${v.decisions || ''}</li>`).join('')}</ul>
      <p style="margin-top:24px;font-size:12px;color:#555">For doctor review. Generated from Hindsight Memory & Clinic Continuity Assistant.</p>
      </body></html>
    `)
    w.document.close()
    w.print()
  }

  return (
    <aside className="right-panel">
      <div className="sidebar-header">
        <span className="brand">Memory & Continuity Panel</span>
        <button className="undo-btn" onClick={onClose}>
          Hide
        </button>
      </div>

      {/* What I've learned (Hindsight reflect) */}
      <div className="panel-section">
        <div className="panel-section-title">
          <span>What I've Learned (Hindsight Reflect)</span>
          <button className="undo-btn" onClick={onRefreshInsights}>
            Refresh insights
          </button>
        </div>
        <div className="panel-box">
          <strong>Doctor Style:</strong>
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {learnedData?.text || 'Click "Refresh insights" or give 👍/👎 feedback to see learned style.'}
          </ReactMarkdown>
          {panelData?.patient_reflection?.text && (
            <div style={{ marginTop: 8, borderTop: '1px solid #1e293b', paddingTop: 6 }}>
              <strong>Patient Patterns:</strong>
              <div>{panelData.patient_reflection.text}</div>
            </div>
          )}
        </div>
      </div>

      {!patient ? (
        <div className="panel-box">Select or mention a patient to inspect their Hindsight memories, timeline, and medicines.</div>
      ) : (
        <>
          <div className="panel-section">
            <div className="panel-section-title">
              <span>{patient.name} ({patient.id})</span>
              <button className="undo-btn" onClick={handleExportPdf}>
                Export PDF
              </button>
            </div>
          </div>

          {/* Recalled Memories */}
          <div className="panel-section">
            <div className="panel-section-title">
              <span>Recalled Memories ({memories.length})</span>
            </div>
            {memories.length === 0 ? (
              <div className="panel-box">No recalled memories yet for this query.</div>
            ) : (
              memories.slice(0, 6).map((m, i) => (
                <div
                  key={i}
                  className={`memory-item-card ${highlightedMemIdx === i ? 'highlighted' : ''}`}
                >
                  <div className="memory-meta">
                    <span>{m.type || 'fact'}</span>
                    <span>{m.source || m.occurred_start || 'Record'}</span>
                  </div>
                  <div>{m.text}</div>
                </div>
              ))
            )}
          </div>

          {/* Medicines, Allergies, Pending Cards */}
          <div className="panel-section">
            <div className="panel-section-title"><span>Medicines & Allergies</span></div>
            {(patient.allergies || []).map((a, i) => (
              <div key={i} className="mini-card danger">Allergy: {a}</div>
            ))}
            {(patient.medicines || []).map((m, i) => (
              <div key={i} className="mini-card">
                <strong>{m.name}</strong> {m.dose} • <em>{m.status}</em>
                {m.reason ? ` (${m.reason})` : ''}
              </div>
            ))}
            {(patient.pending_items || []).map((p, i) => (
              <div key={i} className="mini-card warn">
                Pending: {p.item} {p.due_date ? `(due ${p.due_date})` : ''}
              </div>
            ))}
          </div>

          {/* Visit Timeline */}
          <div className="panel-section">
            <div className="panel-section-title"><span>Visit Timeline</span></div>
            {(patient.visits || []).slice().reverse().map((v, i) => (
              <div key={i} className="mini-card">
                <strong>{v.date}</strong>: {v.findings || v.decisions || 'Visit'}
              </div>
            ))}
          </div>

          {/* Multilingual WhatsApp Patient Message */}
          <div className="panel-section">
            <div className="panel-section-title"><span>Patient Message (WhatsApp)</span></div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
              <select
                className="patient-badge-select"
                value={waLang}
                onChange={(e) => setWaLang(e.target.value)}
              >
                <option value="Telugu">Telugu</option>
                <option value="Hindi">Hindi</option>
                <option value="English">English</option>
              </select>
              <button className="undo-btn" onClick={handleDraftPatientMsg} disabled={waLoading}>
                {waLoading ? '...' : 'Draft Message'}
              </button>
            </div>
            {waMessage && (
              <div className="panel-box">
                <div style={{ whiteSpace: 'pre-wrap' }}>{waMessage}</div>
                <button
                  className="copy-btn"
                  style={{ marginTop: 6 }}
                  onClick={() => navigator.clipboard.writeText(waMessage)}
                >
                  Copy for WhatsApp
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </aside>
  )
}
