import { useAuth } from '../context/AuthContext.jsx';
import { useNavigate } from 'react-router-dom';

const Nav = () => {
  const { apiKey, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <nav className="navbar">
      <div className="navbar-brand">CodeRabbit Clone</div>
      <div className="navbar-links">
        {apiKey ? (
          <>
            <a href="#dashboard" onClick={(e) => {
              e.preventDefault();
              navigate('/dashboard');
            }}>Dashboard</a>
            <a href="#reviews" onClick={(e) => {
              e.preventDefault();
              navigate('/reviews');
            }}>Reviews</a>
            <a href="#prs" onClick={(e) => {
              e.preventDefault();
              navigate('/prs');
            }}>PRs</a>
            <button onClick={(e) => {
              e.preventDefault();
              logout();
              navigate('/login');
            }}>Logout</button>
          </>
        ) : (
          <a href="#login" onClick={(e) => {
            e.preventDefault();
            navigate('/login');
            }}>Login</a>
        )}
      </div>
    </nav>
  );
};

export default Nav;