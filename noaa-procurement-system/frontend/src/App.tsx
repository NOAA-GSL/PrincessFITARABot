import { Navigate, Routes, Route, useParams } from 'react-router';
import Layout from './components/layout/Layout';
import Dashboard from './pages/Dashboard';
import NewProcurement from './pages/NewProcurement';
import PackageDetails from './pages/PackageDetails';
import Packages from './pages/Packages';
import QuickStart from './pages/QuickStart';
import Settings from './pages/Settings';

/** The Quotes step became Items; keep old links and bookmarks working. */
function QuotesRedirect() {
  const { intakeId } = useParams<{ intakeId: string }>();
  return <Navigate to={`/new/${intakeId}/items`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="quick-start" element={<QuickStart />} />
        <Route path="new" element={<NewProcurement />} />
        <Route path="new/:intakeId" element={<NewProcurement />} />
        <Route path="new/:intakeId/items" element={<NewProcurement />} />
        <Route path="new/:intakeId/estimate" element={<NewProcurement />} />
        <Route path="new/:intakeId/compliance" element={<NewProcurement />} />
        <Route path="new/:intakeId/generate" element={<NewProcurement />} />
        <Route path="new/:intakeId/quotes" element={<QuotesRedirect />} />
        <Route path="packages" element={<Packages />} />
        <Route path="packages/:id" element={<PackageDetails />} />
        <Route path="settings" element={<Settings />} />
      </Route>
    </Routes>
  );
}
