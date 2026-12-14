import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { Navbar } from './components/Navbar';
import { Dashboard } from './pages/Dashboard';
import { TaskWorkspace } from './pages/TaskWorkspace';
import { OrchestrationDashboard } from './pages/OrchestrationDashboard';
import { DeliverablesCenter } from './pages/DeliverablesCenter';
import { KnowledgeHub } from './pages/KnowledgeHub';
import { AgentOpsDashboard } from './pages/AgentOpsDashboard';
import { AgentMarketplace } from './pages/AgentMarketplace';
import { EnterpriseAdmin } from './pages/EnterpriseAdmin';
import { DomainSuite } from './pages/DomainSuite';
import { AcceptInvite } from './pages/AcceptInvite';
import { AuthCallback } from './pages/AuthCallback';

export default function App() {
  return (
    <BrowserRouter>
      <div className="min-h-screen bg-gray-950 text-gray-100">
        <Navbar />
        <Routes>
          <Route path="/"              element={<Dashboard />} />
          <Route path="/workspace"     element={<TaskWorkspace />} />
          <Route path="/orchestration" element={<OrchestrationDashboard />} />
          <Route path="/deliverables"  element={<DeliverablesCenter />} />
          <Route path="/knowledge"     element={<KnowledgeHub />} />
          <Route path="/agentops"      element={<AgentOpsDashboard />} />
          <Route path="/marketplace"   element={<AgentMarketplace />} />
          <Route path="/domains"       element={<DomainSuite />} />
          <Route path="/enterprise"    element={<EnterpriseAdmin />} />
          <Route path="/accept-invite" element={<AcceptInvite />} />
          <Route path="/auth/callback" element={<AuthCallback />} />
        </Routes>
      </div>
    </BrowserRouter>
  );
}
