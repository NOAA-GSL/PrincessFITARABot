import { Routes, Route } from 'react-router-dom';
import Layout from './components/layout/Layout';
import Dashboard from './pages/Dashboard';
import NewProcurement from './pages/NewProcurement';
import PackageDetails from './pages/PackageDetails';
import Packages from './pages/Packages';
import QuickStart from './pages/QuickStart';
import Settings from './pages/Settings';

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="quick-start" element={<QuickStart />} />
        <Route path="new" element={<NewProcurement />} />
        <Route path="new/:intakeId" element={<NewProcurement />} />
        <Route path="new/:intakeId/compliance" element={<NewProcurement />} />
        <Route path="new/:intakeId/quotes" element={<NewProcurement />} />
        <Route path="new/:intakeId/generate" element={<NewProcurement />} />
        <Route path="packages" element={<Packages />} />
        <Route path="packages/:id" element={<PackageDetails />} />
        <Route path="settings" element={<Settings />} />
      </Route>
    </Routes>
  );
}
