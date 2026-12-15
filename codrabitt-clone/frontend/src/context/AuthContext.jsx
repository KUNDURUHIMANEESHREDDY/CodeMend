import React, { createContext, useContext, useState } from 'react';

const AuthContext = createContext();

export const AuthProvider = ({ children }) => {
  const [apiKey, setApiKey] = useState(() => {
    try {
      return localStorage.getItem('x-api-key');
    } catch {
      return null;
    }
  });

  const login = (key) => {
    setApiKey(key);
    localStorage.setItem('x-api-key', key);
  };

  const logout = () => {
    setApiKey(null);
    localStorage.removeItem('x-api-key');
  };

  return (
    <AuthContext.Provider value={{ apiKey, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);

export default AuthContext;