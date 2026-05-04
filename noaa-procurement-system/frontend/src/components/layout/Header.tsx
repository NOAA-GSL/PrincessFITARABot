import { useNavigate } from 'react-router-dom';
import { Link } from 'react-router-dom';
import { CloudCog } from 'lucide-react';
import { SplitButton } from '@/components/ui/SplitButton';

export default function Header() {
  const navigate = useNavigate();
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

          <SplitButton
            primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
            items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
          />
        </div>
      </div>
    </header>
  );
}
