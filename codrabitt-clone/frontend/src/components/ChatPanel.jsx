import React, { useState, useEffect, useRef } from 'react';
import { chatAboutPr, getChatHistory } from '../api/client';

const ChatPanel = ({ prId, repoId }) => {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const messagesEndRef = useRef(null);

  useEffect(() => {
    loadHistory();
  }, [prId, repoId]);

  const loadHistory = async () => {
    try {
      const data = await getChatHistory(prId, repoId);
      setMessages(data || []);
    } catch (e) {
      console.error('Failed to load chat history', e);
    }
  };

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const sendMessage = async (e) => {
    e.preventDefault();
    if (!input.trim()) return;

    setLoading(true);
    setError('');

    try {
      const userMessage = input;
      setInput('');
      setMessages((prev) => [
        ...prev,
        { role: 'user', content: userMessage, created_at: new Date().toISOString() },
      ]);

      const response = await chatAboutPr(prId, repoId, userMessage);
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: response.ai_response, created_at: new Date().toISOString() },
      ]);
    } catch (e) {
      setError(e.message || 'Failed to send message');
    } finally {
      setLoading(false);
    }
  };

  if (!prId || !repoId) return null;

  return (
    <div className="chat-panel">
      <div className="chat-panel-header">
        <h3>PR Chat</h3>
        <span className="chat-panel-pr">{prId}</span>
      </div>
      <div className="chat-messages">
        {messages.map((msg, i) => (
          <div
            key={i}
            className={`chat-message ${msg.role}`}
            ref={i === messages.length - 1 ? messagesEndRef : undefined}
          >
            <span className="chat-message-role">{msg.role === 'user' ? 'You' : 'AI'}</span>
            <div className="chat-message-content">{msg.content}</div>
          </div>
        ))}
        {error && <div className="chat-error">{error}</div>}
      </div>
      <div className="chat-input-area">
        <form onSubmit={sendMessage} className="chat-form">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about this PR..."
            disabled={loading}
          />
          <button type="submit" disabled={loading || !input.trim()}>
            Send
          </button>
        </form>
      </div>
    </div>
  );
};

export default ChatPanel;