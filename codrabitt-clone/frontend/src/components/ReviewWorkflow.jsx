import React, { useState } from 'react';

const ReviewWorkflow = ({ finding, onStatusChange }) => {
  const [status, setStatus] = useState(finding.status || 'open');

  const STATUSES = [
    { id: 'open', label: 'Open', color: '#ef4444' },
    { id: 'in_review', label: 'In Review', color: '#3b82f6' },
    { id: 'approved', label: 'Approved', color: '#10b981' },
    { id: 'request_changes', label: 'Request Changes', color: '#f59e0b' },
    { id: 'dismissed', label: 'Dismissed', color: '#64748b' },
  ];

  const handleStatusChange = (newStatus) => {
    setStatus(newStatus);
    onStatusChange(finding.id, newStatus);
  };

  return (
    <div className="review-workflow">
      <div className="review-workflow-header">
        <span className="review-workflow-title">Review Status</span>
        <select
          className="review-workflow-select"
          value={status}
          onChange={(e) => handleStatusChange(e.target.value)}
        >
          {STATUSES.map((s) => (
            <option key={s.id} value={s.id} style={{ color: s.color }}>
              {s.label}
            </option>
          ))}
        </select>
      </div>
      {status === 'request_changes' && (
        <div className="review-workflow-changes">
          <label className="review-workflow-label">Changes requested:</label>
          <textarea
            className="review-workflow-textarea"
            placeholder="Describe required changes..."
            rows={3}
          />
        </div>
      )}
    </div>
  );
};

export default ReviewWorkflow;