import React, { useEffect } from 'react';
import { Route, Routes, Navigate } from 'react-router-dom';
import Login from './pages/Login.jsx';
import Dashboard from './pages/Dashboard.jsx';
import Nav from './components/Nav.jsx';

const App = () => {
  useEffect(() => {
    // Check if user is already logged in
    const apiKey = localStorage.getItem('x-api-key');
    if (apiKey) {
      // Already authenticated, can redirect after a brief moment
      setTimeout(() => {
        // Stay on current page or redirect to dashboard
      }, 100);
    }
  }, []);

  return (
    <div className="app">
      <Nav />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/dashboard" element={
          // Only render Dashboard if user is authenticated
          ({ location }) => {
            const apiKey = localStorage.getItem('x-api-key');
            if (!apiKey) {
              return <Navigate to="/login" state={{ from: location }} />;
            }
            return <Dashboard />;
          }
        } />
        <Route path="/" element={<Navigate to="/login" replace />} />
      </Routes>
    </div>
  );
};

export default App;