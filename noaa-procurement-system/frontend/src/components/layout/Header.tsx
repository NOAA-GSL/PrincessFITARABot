import { Link } from 'react-router-dom';
import { CloudCog, Settings } from 'lucide-react';

export default function Header() {
  return (
    <header className="bg-noaa-navy text-white shadow-lg">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          <Link to="/" className="flex items-center space-x-3">
            <CloudCog className="h-8 w-8 text-noaa-lightblue" />
            <div>
              <h1 className="text-lg font-semibold">NOAA Procurement</h1>
              <p className="text-xs text-gray-300">Package Generator</p>
            </div>
          </Link>

          <nav className="flex items-center space-x-4">
            <Link
              to="/"
              className="px-3 py-2 rounded-md text-sm font-medium hover:bg-noaa-blue transition-colors"
            >
              Dashboard
            </Link>
            <Link
              to="/new"
              className="px-3 py-2 rounded-md text-sm font-medium bg-noaa-lightblue hover:bg-noaa-blue transition-colors"
            >
              New Procurement
            </Link>
            <Link
              to="/settings"
              className="p-2 rounded-md hover:bg-noaa-blue transition-colors"
              title="Settings"
            >
              <Settings className="h-5 w-5" />
            </Link>
          </nav>
        </div>
      </div>
    </header>
  );
}
