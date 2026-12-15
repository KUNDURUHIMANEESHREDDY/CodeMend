import { useAuth } from '../context/AuthContext';
import { listReviews } from '../api/client';

const ReviewsList = () => {
  const { apiKey } = useAuth();
  const [reviews, setReviews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!apiKey) return;
    setLoading(true);
    setError('');
    listReviews()
      .then((data) => setReviews(data))
      .catch((err) => setError(err.message || 'Failed to load reviews'))
      .finally(() => setLoading(false));
  }, [apiKey]);

  if (!apiKey) {
    return null;
  }

  if (loading) {
    return <p>Loading reviews...</p>;
  }

  return (
    <div className="reviews-list">
      <h2>Reviews</h2>
      {error && <p className="error">{error}</p>}
      {reviews.length === 0 ? <p>No reviews found.</p> : (
        <ul>
          {reviews.map((review) => (
            <li key={review.id}>
              <h3>{review.prId || 'PR'}</h3>
              <p>Status: {review.status || 'pending'}</p>
              <p>Generated: {review.generatedAt || 'N/A'}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

export default ReviewsList;