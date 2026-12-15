const API_BASE = 'http://127.0.0.1:8000';

export const login = async (apiKey) => {
  const response = await fetch(`${API_BASE}/api/v1/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': apiKey,
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Login failed');
  }
  return response.json();
};

export const listFindings = async (repoId) => {
  const response = await fetch(`${API_BASE}/api/v1/findings?repoId=${repoId}`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to list findings');
  }
  return response.json();
};

export const listVerificationRuns = async (repoId) => {
  const response = await fetch(`${API_BASE}/api/v1/verify/runs?repoId=${repoId}`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to list verification runs');
  }
  return response.json();
};

export const listTriage = async (prId) => {
  const response = await fetch(`${API_BASE}/api/v1/triage?prId=${prId}`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to list triage');
  }
  return response.json();
};

export const getRepoConfig = async (repoId) => {
  const response = await fetch(`${API_BASE}/api/v1/repo-config?repoId=${repoId}`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to get repo config');
  }
  return response.json();
};

export const generateReview = async (findings, prId, repoId) => {
  const response = await fetch(`${API_BASE}/api/v1/reviews/generate`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
    body: JSON.stringify({ findings, prId, repoId }),
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to generate review');
  }
  return response.json();
};

export const listReviews = async () => {
  const response = await fetch(`${API_BASE}/api/v1/reviews`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to list reviews');
  }
  return response.json();
};

export const chatAboutPr = async (prId, repoId, message) => {
  const response = await fetch(`${API_BASE}/api/v1/chat/pr?prId=${encodeURIComponent(prId)}&repoId=${encodeURIComponent(repoId)}&message=${encodeURIComponent(message)}`, {
    method: 'POST',
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to send chat message');
  }
  return response.json();
};

export const getChatHistory = async (prId, repoId) => {
  const url = repoId
    ? `${API_BASE}/api/v1/chat/pr/${encodeURIComponent(prId)}/history?repoId=${encodeURIComponent(repoId)}`
    : `${API_BASE}/api/v1/chat/pr/${encodeURIComponent(prId)}/history`;
  const response = await fetch(url, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to get chat history');
  }
  return response.json();
};

export const listRepos = async () => {
  const response = await fetch(`${API_BASE}/api/v1/repos`, {
    headers: {
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to list repos');
  }
  return response.json();
};

export const createRepo = async (repoData) => {
  const response = await fetch(`${API_BASE}/api/v1/repos`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
    body: JSON.stringify(repoData),
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to create repo');
  }
  return response.json();
};

export const updateTriageItem = async (triageItemId, column) => {
  const response = await fetch(`${API_BASE}/api/v1/triage`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': localStorage.getItem('x-api-key') || '',
    },
    body: JSON.stringify({ triage_item_id: triageItemId, column }),
  });
  if (!response.ok) {
    const err = await response.text();
    throw new Error(err || 'Failed to update triage item');
  }
  return response.json();
};
