import { FormEvent, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { CheckCircle2, Users } from 'lucide-react';
import { useEnterprise } from '../context/EnterpriseContext';
import { acceptWorkspaceInvitation } from '../services/api';

export function AcceptInvite() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { setAuthSession } = useEnterprise();
  const token = params.get('token') || '';
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!token) {
      setError('This invitation link is missing its token. Ask the workspace administrator for a new invitation.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const result = await acceptWorkspaceInvitation({ token, full_name: fullName.trim(), password });
      setAuthSession(result.access_token, result.user);
      navigate('/', { replace: true });
    } catch (err: unknown) {
      const message = err && typeof err === 'object' && 'detail' in err
        ? String((err as { detail: unknown }).detail)
        : err instanceof Error ? err.message : 'Could not accept this invitation.';
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-lg items-center px-4 py-10">
      <section className="w-full rounded-2xl border border-gray-800 bg-gray-900/70 p-7 shadow-xl">
        <div className="mb-5 flex h-12 w-12 items-center justify-center rounded-xl bg-violet-600/20 text-violet-300">
          <Users className="h-6 w-6" />
        </div>
        <h1 className="text-2xl font-bold text-white">Join a workspace</h1>
        <p className="mt-2 text-sm text-gray-400">Create your account to accept the invitation and join your team.</p>
        {error && <p role="alert" className="mt-5 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">{error}</p>}
        {!error && !token && <p role="alert" className="mt-5 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-200">Invitation token not found in this link.</p>}
        {token && (
          <form onSubmit={submit} className="mt-6 space-y-4">
            <label className="block text-sm text-gray-300">
              Your name
              <input required autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-2 text-white" />
            </label>
            <label className="block text-sm text-gray-300">
              Create a password
              <input required minLength={12} autoComplete="new-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-2 text-white" />
              <span className="mt-1 block text-xs text-gray-500">Use at least 12 characters.</span>
            </label>
            <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 py-2.5 font-semibold text-white hover:bg-violet-500 disabled:opacity-60">
              <CheckCircle2 className="h-4 w-4" /> {busy ? 'Joining workspace…' : 'Accept invitation'}
            </button>
          </form>
        )}
        <p className="mt-5 text-center text-xs text-gray-500">Already have an account? <Link to="/enterprise" className="text-violet-300 hover:text-violet-200">Sign in</Link></p>
      </section>
    </main>
  );
}
