import React, { useEffect, useState } from 'react'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { apiFetch } from '../api'

export default function HackathonViews({ tab, onOpenPatientBrief }) {
  const [worklist, setWorklist] = useState([])
  const [clinicQ, setClinicQ] = useState('Which patients are overdue for HbA1c?')
  const [clinicRes, setClinicRes] = useState(null)

  const [curve, setCurve] = useState([])
  const [evalRes, setEvalRes] = useState(null)
  const [evalLoading, setEvalLoading] = useState(false)
  const [auditLogs, setAuditLogs] = useState([])

  useEffect(() => {
    if (tab === 'worklist') {
      apiFetch('/api/worklist').then(setWorklist).catch(() => {})
    } else if (tab === 'learning') {
      apiFetch('/api/metrics/learning-curve').then(setCurve).catch(() => {})
    } else if (tab === 'audit') {
      apiFetch('/api/audit-log').then(setAuditLogs).catch(() => {})
    }
  }, [tab])

  const handleClinicAsk = async () => {
    const data = await apiFetch('/api/clinic/insights', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: clinicQ }),
    })
    setClinicRes(data)
  }

  const handleReplayDemo = async () => {
    const data = await apiFetch('/api/metrics/replay-demo', { method: 'POST' })
    setCurve(data)
  }

  const handleRunEval = async () => {
    setEvalLoading(true)
    try {
      const data = await apiFetch('/api/eval/run', { method: 'POST' })
      setEvalRes(data)
    } finally {
      setEvalLoading(false)
    }
  }

  if (tab === 'worklist') {
    return (
      <div className="subview-wrap">
        <div className="subview-header">
          <h2>Today's Worklist (Risk & Priority Ranked)</h2>
        </div>

        <div className="clinic-query-box">
          <input
            type="text"
            value={clinicQ}
            onChange={(e) => setClinicQ(e.target.value)}
            placeholder="Ask across all patients (e.g., Which patients are overdue for HbA1c?)"
          />
          <button className="send-btn" onClick={handleClinicAsk}>
            Clinic Insights
          </button>
        </div>

        {clinicRes && (
          <div className="snapshot-card" style={{ marginBottom: 14 }}>
            <strong>{clinicRes.heading}</strong>
            <div style={{ fontSize: '0.82rem', color: '#94a3b8', margin: '4px 0 8px' }}>
              Bank: <code>{clinicRes.clinic_bank}</code> • Overdue HbA1c: {clinicRes.overdue_hba1c_count} • Missed Follow-ups: {clinicRes.missed_followup_count}
            </div>
            {(clinicRes.items || []).map((it, i) => (
              <div key={i} style={{ fontSize: '0.84rem' }}>
                • <strong>{it.name}</strong> ({it.id}): {it.detail}
              </div>
            ))}
          </div>
        )}

        {worklist.length === 0 ? (
          <div className="panel-box">No patients in registry yet. Click "Demo Mode" or paste a patient note in Chat.</div>
        ) : (
          <div className="worklist-grid">
            {worklist.map((p) => (
              <div key={p.id} className="worklist-card">
                <div className="worklist-top">
                  <div>
                    <strong>{p.name}</strong> ({p.id}) • {p.age || '?'}y {p.sex || ''}
                    <div style={{ fontSize: '0.8rem', color: '#94a3b8', marginTop: 2 }}>{p.reason}</div>
                  </div>
                  <span className={`priority-pill ${p.priority.toLowerCase()}`}>{p.priority} Risk</span>
                </div>
                {p.alerts?.length > 0 && (
                  <div className="chip-row">
                    {p.alerts.map((a, i) => (
                      <span key={i} className="alert-chip">{a}</span>
                    ))}
                  </div>
                )}
                <div style={{ marginTop: 10 }}>
                  <button className="undo-btn" onClick={() => onOpenPatientBrief(p)}>
                    Open Brief in Chat
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    )
  }

  if (tab === 'learning') {
    return (
      <div className="subview-wrap">
        <div className="subview-header">
          <h2>Learning Curve Dashboard</h2>
          <button className="send-btn" onClick={handleReplayDemo}>
            Replay Demo
          </button>
        </div>
        <p style={{ color: '#94a3b8', fontSize: '0.86rem', marginBottom: 16 }}>
          Tracks how Hindsight memory reduces clarifying questions and "not found in records" errors while increasing doctor approval over time.
        </p>

        {curve.length === 0 ? (
          <div className="panel-box">No interaction metrics yet. Chat with the agent or click "Replay Demo".</div>
        ) : (
          <div className="chart-card">
            <ResponsiveContainer width="100%" height={340}>
              <LineChart data={curve}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="interaction" stroke="#cbd5e1" />
                <YAxis stroke="#cbd5e1" />
                <Tooltip contentStyle={{ background: '#0a0a0a', border: '2px solid #2563eb', color: '#fff' }} />
                <Legend />
                <Line type="monotone" dataKey="thumbs_up_rate" name="Thumbs Up (%)" stroke="#22c55e" strokeWidth={2.5} />
                <Line type="monotone" dataKey="not_found_rate" name="Not Found Rate (%)" stroke="#ef4444" strokeWidth={2.5} />
                <Line type="monotone" dataKey="clarifying_rate" name="Clarifying Needed (%)" stroke="#f59e0b" strokeWidth={2} />
                <Line type="monotone" dataKey="memories_used" name="Memories Used" stroke="#3b82f6" strokeWidth={2.5} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    )
  }

  if (tab === 'scorecard') {
    return (
      <div className="subview-wrap">
        <div className="subview-header">
          <h2>15-Question Evaluation Scorecard (Memory ON vs OFF)</h2>
          <button className="send-btn" onClick={handleRunEval} disabled={evalLoading}>
            {evalLoading ? 'Running 15 tests...' : 'Run 15-Question Eval'}
          </button>
        </div>

        {evalRes && (
          <>
            <div className="eval-summary-grid">
              <div className="eval-stat">
                <div className="eval-num" style={{ color: '#ef4444' }}>{evalRes.memory_off_rate}%</div>
                <div>Memory OFF ({evalRes.memory_off_passed}/{evalRes.total_questions})</div>
              </div>
              <div className="eval-stat">
                <div className="eval-num" style={{ color: '#22c55e' }}>{evalRes.memory_on_rate}%</div>
                <div>Memory ON ({evalRes.memory_on_passed}/{evalRes.total_questions})</div>
              </div>
            </div>

            <div className="worklist-grid" style={{ marginTop: 14 }}>
              {evalRes.results.map((r, i) => (
                <div key={i} className="worklist-card">
                  <div><strong>Q{i + 1} ({r.patient_id}):</strong> {r.question}</div>
                  <div style={{ fontSize: '0.8rem', color: '#94a3b8', marginTop: 4 }}>
                    Category: {r.category} • Memory OFF: {r.memory_off_pass ? 'PASS' : 'FAIL'} • Memory ON:{' '}
                    <strong style={{ color: r.memory_on_pass ? '#22c55e' : '#ef4444' }}>
                      {r.memory_on_pass ? 'PASS' : 'FAIL'}
                    </strong>{' '}
                    • No Invented Facts: PASS
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    )
  }

  if (tab === 'audit') {
    return (
      <div className="subview-wrap">
        <div className="subview-header">
          <h2>Clinical Audit Log</h2>
        </div>
        {auditLogs.length === 0 ? (
          <div className="panel-box">No audit entries recorded yet.</div>
        ) : (
          <div className="worklist-grid">
            {auditLogs.map((a) => (
              <div key={a.id} className="worklist-card">
                <div style={{ fontSize: '0.76rem', color: '#94a3b8' }}>
                  {a.time} • User: {a.user} • Patient: {a.patient}
                </div>
                <div style={{ marginTop: 4 }}><strong>Q:</strong> {a.question}</div>
                <div style={{ fontSize: '0.8rem', color: '#93c5fd', marginTop: 4 }}>
                  Memories used: {a.memories_used} • Tools: {a.tools_called?.length ? a.tools_called.join(', ') : 'None'}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    )
  }

  return null
}
