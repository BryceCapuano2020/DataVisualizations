import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { HomeFeed } from './pages/HomeFeed';
import { StoryPage } from './pages/StoryPage';
import { ReviewQueue } from './pages/ReviewQueue';
import { DraftReview } from './pages/DraftReview';

function App() {
  return (
    <BrowserRouter>
      <div className="min-h-screen bg-surface">
        <Routes>
          <Route path="/" element={<HomeFeed />} />
          <Route path="/story/:slug" element={<StoryPage />} />
          <Route path="/review" element={<ReviewQueue />} />
          <Route path="/review/:id" element={<DraftReview />} />
        </Routes>
      </div>
    </BrowserRouter>
  );
}

export default App;
