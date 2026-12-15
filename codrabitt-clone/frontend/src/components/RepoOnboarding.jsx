import React, { useState } from 'react';
import { createRepo } from '../api/client';

const RepoOnboarding = ({ onRepoCreated }) => {
  const [repoId, setRepoId] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [defaultSeverity, setDefaultSeverity] = useState('medium');
  const [autoTriage, setAutoTriage] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSuccess('');

    try {
      const response = await createRepo({
        repo_id: repoId,
        name,
        description,
        default_severity: defaultSeverity,
        auto_triage: autoTriage,
      });
      setSuccess('Repository connected successfully!');
      onRepoCreated(response);
    } catch (e) {
      setError(e.message || 'Failed to connect repository');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="repo-onboarding">
      <div className="repo-onboarding-header">
        <h3>Connect Repository</h3>
        <p>Connect your GitHub or GitLab repository to start AI-powered code reviews.</p>
      </div>
      {error && <div className="repo-onboarding-error">{error}</div>}
      {success && <div className="repo-onboarding-success">{success}</div>}
      <form onSubmit={handleSubmit} className="repo-onboarding-form">
        <div className="form-group">
          <label>Repository ID</label>
          <input
            type="text"
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
            placeholder="e.g., my-org/my-repo"
            required
          />
        </div>
        <div className="form-group">
          <label>Repository Name</label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g., My Repository"
          />
        </div>
        <div className="form-group">
          <label>Description</label>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description"
          />
        </div>
        <div className="form-group">
          <label>Default Severity</label>
          <select
            value={defaultSeverity}
            onChange={(e) => setDefaultSeverity(e.target.value)}
          >
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
          </select>
        </div>
        <div className="form-group form-checkbox">
          <label>
            <input
              type="checkbox"
              checked={autoTriage}
              onChange={(e) => setAutoTriage(e.target.checked)}
            />
            Enable auto-triage
          </label>
        </div>
        <button type="submit" disabled={loading} className="btn-primary">
          {loading ? 'Connecting...' : 'Connect Repository'}
        </button>
      </form>
    </div>
  );
};

export default RepoOnboarding;