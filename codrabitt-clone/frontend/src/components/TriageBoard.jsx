import React, { useState, useEffect } from 'react';
import { updateTriageItem } from '../api/client';

const TRIAGE_COLUMNS = [
  { id: 'in_review', label: 'In Review', color: '#3b82f6' },
  { id: 'approved', label: 'Approved', color: '#10b981' },
  { id: 'safe_to_close', label: 'Safe to Close', color: '#6366f1' },
  { id: 'dismissed', label: 'Dismissed', color: '#64748b' },
];

const TriageBoard = ({ prId }) => {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [draggingId, setDraggingId] = useState(null);

  useEffect(() => {
    loadItems();
  }, [prId]);

  const loadItems = async () => {
    try {
      const response = await fetch(
        `http://127.0.0.1:8000/api/v1/triage?prId=${encodeURIComponent(prId)}`,
        {
          headers: {
            'X-API-Key': localStorage.getItem('x-api-key') || '',
          },
        }
      );
      if (response.ok) {
        const data = await response.json();
        setItems(data.triage || []);
      }
    } catch (e) {
      console.error('Failed to load triage', e);
    } finally {
      setLoading(false);
    }
  };

  const moveItem = async (item, newColumn) => {
    try {
      await updateTriageItem(item.triage_item_id, newColumn);
      setItems(items.map((i) =>
        i.triage_item_id === item.triage_item_id ? { ...i, column: newColumn } : i
      ));
    } catch (e) {
      console.error('Failed to move item', e);
    }
  };

  if (loading) return <div className="triage-loading">Loading triage board...</div>;

  const columnItems = {};
  TRIAGE_COLUMNS.forEach((col) => {
    columnItems[col.id] = items.filter((i) => i.column === col.id);
  });

  return (
    <div className="triage-board">
      <div className="triage-board-header">
        <h3>Triage Board</h3>
        <p className="triage-pr-id">PR: {prId}</p>
      </div>
      <div className="triage-columns">
        {TRIAGE_COLUMNS.map((col) => (
          <div
            key={col.id}
            className="triage-column"
            style={{ borderLeft: `4px solid ${col.color}` }}
          >
            <div className="triage-column-header">
              <span className="triage-column-label">{col.label}</span>
              <span className="triage-column-count">{columnItems[col.id].length}</span>
            </div>
            <div className="triage-column-items">
              {columnItems[col.id].map((item) => (
                <div
                  key={item.triage_item_id}
                  className="triage-item"
                  draggable
                  onDragStart={() => setDraggingId(item.triage_item_id)}
                  onDragEnd={() => setDraggingId(null)}
                >
                  <div className="triage-item-title">{item.pr_id}</div>
                  <div className="triage-item-meta">
                    Updated: {new Date(item.updated_at).toLocaleDateString()}
                  </div>
                  <div
                    className="triage-item-actions"
                    onClick={(e) => {
                      e.stopPropagation();
                      const columns = TRIAGE_COLUMNS.map((c) => c.id);
                      const currentIdx = columns.indexOf(item.column);
                      const nextIdx = (currentIdx + 1) % columns.length;
                      moveItem(item, columns[nextIdx]);
                    }}
                  >
                    →
                  </div>
                </div>
              ))}
              {columnItems[col.id].length === 0 && (
                <div className="triage-empty">No items</div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export default TriageBoard;