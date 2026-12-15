import React, { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext.jsx';
import { listFindings, listVerificationRuns, listTriage, getRepoConfig, listRepos } from '../api/client';
import TriageBoard from '../components/TriageBoard';
import ReviewWorkflow from '../components/ReviewWorkflow';
import ChatPanel from '../components/ChatPanel';
import RepoOnboarding from '../components/RepoOnboarding';
import PRList from '../components/PRList';

const Dashboard = () => {
  const { apiKey } = useAuth();
  const [repos, setRepos] = useState([]);
  const [findings, setFindings] = useState([]);
  const [verifyRuns, setVerifyRuns] = useState([]);
  const [triage, setTriage] = useState([]);
  const [repoConfig, setRepoConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedFindingId, setSelectedFindingId] = useState(null);
  const [selectedFindingStatus, setSelectedFindingStatus] = useState('open');
  const [chatPrId, setChatPrId] = useState('');
  const [chatRepoId, setChatRepoId] = useState('');

  const loadData = async () => {
    if (!apiKey) return;
    setLoading(true);
    setError('');
    try {
      setRepos(['codemend-codebase']);

      try {
        const repoData = await listRepos();
        setRepos(repoData.repos || ['codemend-codebase']);
      } catch (e) {
        // Repos endpoint may not have data yet
      }

      try {
        const data = await listFindings('codemend-codebase');
        setFindings(data.findings || []);
      } catch (e) {
        // Findings endpoint may not have data yet
      }

      try {
        const vdata = await listVerificationRuns('codemend-codebase');
        setVerifyRuns(vdata.runs || []);
      } catch (e) {
        // Verification runs endpoint may not have data yet
      }

      try {
        const tdata = await listTriage('pr/1');
        setTriage(tdata.triage || []);
      } catch (e) {
        // Triage endpoint may not have data yet
      }

      try {
        const rdata = await getRepoConfig('codemend-codebase');
        setRepoConfig(rdata);
      } catch (e) {
        // Repo config may not exist yet
      }
    } catch (e) {
      setError(e.message || 'Failed to load data');
    } finally {
      setLoading(false);
    }
  };

  const handleFindingStatusChange = (findingId, newStatus) => {
    setSelectedFindingStatus(newStatus);
  };

  const handleRepoCreated = (repoData) => {
    setRepos((prev) => [...prev, repoData.repo_id]);
  };

  useEffect(() => {
    loadData();
  }, [apiKey]);

  if (!apiKey) {
    return null; // Redirect to login
  }

  return (
    <div className="dashboard-page">
      <h2>Dashboard</h2>
      <nav className="dashboard-nav">
        <button
          className={`nav-tab ${activeTab === 'overview' ? 'active' : ''}`}
          onClick={() => setActiveTab('overview')}
        >
          Overview
        </button>
        <button
          className={`nav-tab ${activeTab === 'triage' ? 'active' : ''}`}
          onClick={() => setActiveTab('triage')}
        >
          Triage Board
        </button>
        <button
          className={`nav-tab ${activeTab === 'review' ? 'active' : ''}`}
          onClick={() => setActiveTab('review')}
        >
          Review Workflow
        </button>
        <button
          className={`nav-tab ${activeTab === 'chat' ? 'active' : ''}`}
          onClick={() => setActiveTab('chat')}
        >
          PR Chat
        </button>
        <button
          className={`nav-tab ${activeTab === 'onboarding' ? 'active' : ''}`}
          onClick={() => setActiveTab('onboarding')}
        >
          Connect Repo
        </button>
      </nav>
      {error && <p className="error">{error}</p>}
      {loading ? (
        <p>Loading...</p>
      ) : (
        <div className="dashboard-grid">
          <div className="repo-sidebar">
            <h3>Repositories</h3>
            <ul>
              {repos.map((repo) => (
                <li key={repo} onClick={() => {/* handle repo select */}}>
                  {repo}
                </li>
              ))}
            </ul>
          </div>
          <div className="main-content">
            <div className="section">
              <h3>PR List</h3>
              <PRList />
            </div>
            <div className="section">
              <h3>Verification Runs</h3>
              <p>Total: {verifyRuns.length}</p>
            </div>
            <div className="section">
              <h3>Findings</h3>
              <p>Total: {findings.length}</p>
            </div>
            {repoConfig && (
              <div className="section">
                <h3>Repo Config</h3>
                <pre>{JSON.stringify(repoConfig, null, 2)}</pre>
              </div>
            )}
          </div>
        </div>
      )}
      {activeTab === 'overview' && (
        <div className="dashboard-overview">
          <div className="overview-grid">
            <div className="overview-card">
              <h4>Findings</h4>
              <p>{findings.length}</p>
            </div>
            <div className="overview-card">
              <h4>Verification Runs</h4>
              <p>{verifyRuns.length}</p>
            </div>
            <div className="overview-card">
              <h4>Triage Items</h4>
              <p>{triage.length}</p>
            </div>
            <div className="overview-card">
              <h4>Repositories</h4>
              <p>{repos.length}</p>
            </div>
          </div>
        </div>
      )}
      {activeTab === 'triage' && (
        <div className="dashboard-triage">
          <TriageBoard prId={chatPrId || 'pr/1'} />
        </div>
      )}
      {activeTab === 'review' && (
        <div className="dashboard-review">
          <h3>Review Workflow</h3>
          {selectedFindingId ? (
            <>
              <p>Finding ID: {selectedFindingId}</p>
              <ReviewWorkflow
                finding={{ id: selectedFindingId, status: selectedFindingStatus }}
                onStatusChange={handleFindingStatusChange}
              />
            </>
          ) : (
            <p>Select a finding from the findings list to review.</p>
          )}
        </div>
      )}
      {activeTab === 'chat' && (
        <div className="dashboard-chat">
          <h3>PR Chat</h3>
          <div className="chat-controls">
            <input
              type="text"
              placeholder="PR ID (e.g., pr/123)"
              value={chatPrId}
              onChange={(e) => setChatPrId(e.target.value)}
            />
            <input
              type="text"
              placeholder="Repo ID"
              value={chatRepoId}
              onChange={(e) => setChatRepoId(e.target.value)}
            />
          </div>
          {chatPrId && chatRepoId && <ChatPanel prId={chatPrId} repoId={chatRepoId} />}
        </div>
      )}
      {activeTab === 'onboarding' && (
        <div className="dashboard-onboarding">
          <RepoOnboarding onRepoCreated={handleRepoCreated} />
        </div>
      )}
    </div>
  );
};

export default Dashboard;