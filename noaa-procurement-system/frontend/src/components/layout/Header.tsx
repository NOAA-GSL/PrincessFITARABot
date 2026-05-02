import { Link } from 'react-router-dom';
import { CloudCog, FilePlus } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export default function Header() {
  return (
    <header className="bg-noaa-navy text-white shadow-lg sticky top-0 z-10">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          <Link to="/" className="flex items-center space-x-3">
            <CloudCog className="h-8 w-8 text-noaa-lightblue" />
            <div>
              <h1 className="text-lg font-semibold">NOAA Procurement</h1>
              <p className="text-xs text-gray-300">Package Generator</p>
            </div>
          </Link>

          <Link to="/new">
            <Button variant="primary" size="md" className="!bg-noaa-lightblue hover:!bg-noaa-blue">
              <FilePlus className="h-4 w-4 mr-2" />
              New procurement
            </Button>
          </Link>
        </div>
      </div>
    </header>
  );
}
