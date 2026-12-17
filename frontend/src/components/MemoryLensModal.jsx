import React from 'react'

export default function MemoryLensModal({ data, loading, onClose }) {
  if (!loading && !data) return null

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <strong>Memory Lens — Side-by-Side Comparison</strong>
            {data?.patient && (
              <span className="status-badge" style={{ marginLeft: 10 }}>
                {data.patient.name} ({data.patient.id})
              </span>
            )}
          </div>
          <button className="undo-btn" onClick={onClose}>
            Close
          </button>
        </div>

        {loading ? (
          <div style={{ padding: 24, textAlign: 'center', color: '#cbd5e1' }}>
            Running the same question without memory and with Hindsight memory...
          </div>
        ) : (
          <>
            <div style={{ fontSize: '0.84rem', color: '#94a3b8', marginBottom: 12 }}>
              <strong>Question:</strong> {data.question}
            </div>

            <div className="lens-grid">
              <div className="lens-col generic">
                <div className="lens-col-title">Without Memory (Generic)</div>
                <div className="lens-body">{data.without_memory}</div>
              </div>

              <div className="lens-col memory">
                <div className="lens-col-title">With Hindsight Memory (Personalized)</div>
                <div className="lens-body">{data.with_memory}</div>
              </div>
            </div>

            {data.memory_facts?.length > 0 && (
              <div style={{ marginTop: 14 }}>
                <div style={{ fontSize: '0.82rem', fontWeight: 700, color: '#93c5fd', marginBottom: 6 }}>
                  Facts Only Hindsight Memory Knew:
                </div>
                <div className="chip-row">
                  {data.memory_facts.map((f, i) => (
                    <span key={i} className="memory-highlight-chip">
                      {f.fact} <em>({f.source})</em>
                    </span>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
