import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';
import { EnterpriseProvider } from './context/EnterpriseContext';

const container = document.getElementById('root');
if (!container) throw new Error('Root element not found');

createRoot(container).render(
  <StrictMode>
    <EnterpriseProvider>
      <App />
    </EnterpriseProvider>
  </StrictMode>,
);
