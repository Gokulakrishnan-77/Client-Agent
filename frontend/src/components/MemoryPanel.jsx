import React, { useState } from 'react'

function cleanText(raw) {
  if (!raw) return ''
  return String(raw)
    .replace(/[#*_`>]+/g, '')
    .replace(/^\s*[-•\d.)]+\s*/, '')
    .trim()
}

function formatMemoryLine(m) {
  const fact = cleanText((m.text || '').split('\n')[0]).slice(0, 72)
  const rawDate = m.occurred_start ? String(m.occurred_start).slice(0, 10) : cleanText(m.source || 'Record')
  const type = cleanText(m.type || 'Fact')
  return `${fact} - ${rawDate} - ${type}`
}

export default function MemoryPanel({
  activePatient,
  panelData,
  recalledMemories,
  highlightedMemIdx,
  learnedData,
  insightsLoading,
  memoryStats,
  onRefreshInsights,
  onClose,
}) {
  const [showAllMemories, setShowAllMemories] = useState(false)

  const patient = panelData?.patient || activePatient
  const memories = recalledMemories?.length ? recalledMemories : panelData?.recalled_memories || []
  const visibleMemories = showAllMemories ? memories : memories.slice(0, 5)

  const activeMeds = (patient?.medicines || []).filter(
    (m) => String(m.status || 'active').toLowerCase() !== 'stopped'
  )
  const allergies = patient?.allergies || []
  const pendingItems = (patient?.pending_items || []).filter(
    (p) => String(p.status || 'pending').toLowerCase() !== 'completed'
  )
  const visits = patient?.visits || []
  const lastVisitDate = visits.length > 0 ? visits[visits.length - 1].date : null

  const doctorBullets = (learnedData?.doctor_bullets || []).slice(0, 3).map(cleanText).filter(Boolean)
  const patientBullets = (learnedData?.patient_bullets || []).slice(0, 3).map(cleanText).filter(Boolean)

  const storedCount = memoryStats?.stored ?? panelData?.memory_stats?.stored ?? memories.length
  const usedCount = memoryStats?.used ?? Math.min(memories.length, 5)
  const correctionsCount =
    memoryStats?.corrections_applied ?? panelData?.memory_stats?.corrections_applied ?? 0

  return (
    <aside className="right-panel">
      <div className="sidebar-header">
        <span className="brand">Memory &amp; Continuity</span>
        <button className="undo-btn" onClick={onClose} aria-label="Collapse memory panel">
          ✕
        </button>
      </div>

      {/* 1. Used in this answer */}
      <div className="panel-section">
        <div className="panel-section-title">
          <span>Used in this answer</span>
          {memories.length > 5 && (
            <button className="undo-btn" onClick={() => setShowAllMemories((v) => !v)}>
              {showAllMemories ? 'Show less' : `Show all (${memories.length})`}
            </button>
          )}
        </div>
        {memories.length === 0 ? (
          <div className="panel-box">No memories used yet.</div>
        ) : (
          <div className="panel-list">
            {visibleMemories.map((m, i) => (
              <div
                key={i}
                className={`memory-line-item ${highlightedMemIdx === i ? 'highlighted' : ''}`}
              >
                {formatMemoryLine(m)}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. Patient at a glance */}
      <div className="panel-section">
        <div className="panel-section-title">
          <span>Patient at a glance{patient?.name ? ` — ${patient.name}` : ''}</span>
        </div>
        {!patient ? (
          <div className="panel-box">No active patient selected.</div>
        ) : (
          <div className="glance-grid">
            <div className="mini-card">
              <div className="mini-card-label">Current medicines</div>
              <div>
                {activeMeds.length > 0
                  ? activeMeds.map((m) => `${m.name}${m.dose ? ' ' + m.dose : ''}`).join(', ')
                  : 'None recorded'}
              </div>
            </div>

            <div className={`mini-card ${allergies.length > 0 ? 'warn' : ''}`}>
              <div className="mini-card-label">Allergies and reactions</div>
              <div>{allergies.length > 0 ? allergies.join(', ') : 'None recorded'}</div>
            </div>

            <div className={`mini-card ${pendingItems.length > 0 ? 'warn' : ''}`}>
              <div className="mini-card-label">Pending or overdue items</div>
              <div>
                {pendingItems.length > 0
                  ? pendingItems
                      .map((p) => `${p.item}${p.due_date ? ` (due ${p.due_date})` : ''}`)
                      .join(', ')
                  : 'None recorded'}
              </div>
            </div>

            <div className="mini-card">
              <div className="mini-card-label">Last visit date</div>
              <div>{lastVisitDate || 'None recorded'}</div>
            </div>
          </div>
        )}
      </div>

      {/* 3. What I've learned */}
      <div className="panel-section">
        <div className="panel-section-title">
          <span>What I&apos;ve learned</span>
          <button className="undo-btn" onClick={onRefreshInsights} disabled={insightsLoading}>
            {insightsLoading ? '...' : 'Refresh insights'}
          </button>
        </div>
        <div className="panel-box">
          <div className="mini-card-label">Doctor preferences</div>
          {doctorBullets.length === 0 ? (
            <div>Learns from your corrections.</div>
          ) : (
            <ul className="clean-bullets">
              {doctorBullets.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
          )}

          {patient && (
            <>
              <div className="mini-card-label" style={{ marginTop: 8 }}>
                Patient patterns
              </div>
              {patientBullets.length === 0 ? (
                <div>Click Refresh insights to summarize patterns.</div>
              ) : (
                <ul className="clean-bullets">
                  {patientBullets.map((b, i) => (
                    <li key={i}>{b}</li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      </div>

      {/* 4. Memory impact */}
      <div className="memory-impact-line">
        {storedCount} memories stored - {usedCount} used in this answer - {correctionsCount} corrections applied.
      </div>
    </aside>
  )
}
