import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { exchangeSsoCode } from '../services/api';
import { useEnterprise } from '../context/EnterpriseContext';

export function AuthCallback() {
  const { setAuthSession } = useEnterprise();
  const navigate = useNavigate();
  const [message, setMessage] = useState('Completing secure sign-in…');
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const params = new URLSearchParams(window.location.hash.slice(1));
    const code = params.get('code');
    const returnTo = params.get('return_to') || '/enterprise';
    const safeReturnTo = returnTo.startsWith('/') && !returnTo.startsWith('//') && !returnTo.includes('\\')
      ? returnTo
      : '/enterprise';
    const error = params.get('error');
    window.history.replaceState(null, '', window.location.pathname);

    if (error || !code) {
      setMessage('Sign-in could not be completed. Return to Enterprise settings and try again.');
      return;
    }

    exchangeSsoCode(code)
      .then((result) => {
        setAuthSession(result.access_token, result.user);
        navigate(safeReturnTo, { replace: true });
      })
      .catch(() => setMessage('This sign-in link expired or was already used. Start a new sign-in.'));
  }, [navigate, setAuthSession]);

  return (
    <main className="mx-auto max-w-xl px-4 py-24 text-center">
      <div className="rounded-2xl border border-gray-800 bg-gray-900 p-8">
        <h1 className="text-xl font-semibold text-white">Enterprise sign-in</h1>
        <p className="mt-3 text-sm text-gray-400" role="status">{message}</p>
        {message !== 'Completing secure sign-in…' && (
          <Link to="/enterprise" className="mt-5 inline-block rounded-lg bg-violet-600 px-4 py-2 text-sm text-white">
            Return to sign in
          </Link>
        )}
      </div>
    </main>
  );
}
