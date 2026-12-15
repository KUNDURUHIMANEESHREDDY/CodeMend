import React, { useState, useEffect } from 'react';

const PRList = ({ prId }) => {
  const [prs, setPrs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    loadPrs();
  }, []);

  const loadPrs = async () => {
    try {
      const response = await fetch('http://127.0.0.1:8000/api/v1/prs', {
        headers: {
          'X-API-Key': localStorage.getItem('x-api-key') || '',
        },
      });
      if (response.ok) {
        const data = await response.json();
        setPrs(data.prs || []);
      }
    } catch (e) {
      setError('Failed to load PRs');
    } finally {
      setLoading(false);
    }
  };

  const STATUS_BADGES = {
    open: { label: 'Open', color: '#3b82f6' },
    merged: { label: 'Merged', color: '#10b981' },
    closed: { label: 'Closed', color: '#ef4444' },
    draft: { label: 'Draft', color: '#64748b' },
  };

  if (loading) return <div className="pr-loading">Loading PRs...</div>;
  if (error) return <div className="pr-error">{error}</div>;

  return (
    <div className="pr-list">
      <div className="pr-list-header">
        <h2>Pull Requests</h2>
      </div>
      <div className="pr-table">
        <table>
          <thead>
            <tr>
              <th>PR ID</th>
              <th>Repo</th>
              <th>Author</th>
              <th>Status</th>
              <th>Review Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {prs.map((pr) => (
              <tr key={pr.id}>
                <td className="pr-id">{pr.id}</td>
                <td>{pr.repo_id || '-'}</td>
                <td>{pr.author || '-'}</td>
                <td>
                  <span className="status-badge" style={{ color: (STATUS_BADGES[pr.status] || STATUS_BADGES.open).color }}>
                    {(STATUS_BADGES[pr.status] || STATUS_BADGES.open).label}
                  </span>
                </td>
                <td>
                  <span className="review-badge" style={{ backgroundColor: '#f3f4f6', color: '#374151' }}>
                    Pending
                  </span>
                </td>
                <td className="pr-actions">
                  <button
                    className="btn btn-sm"
                    onClick={() => { if (prId) prId; }}
                  >
                    View
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default PRList;