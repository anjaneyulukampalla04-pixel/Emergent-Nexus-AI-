import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import type { User, Workspace } from '../types/enterprise';
import type { Locale } from '../i18n';
import { getMe, getWorkspaces } from '../services/api';

interface EnterpriseContextValue {
  user: User | null;
  token: string | null;
  workspaceId: string;
  workspaces: Workspace[];
  locale: Locale;
  setLocale: (loc: Locale) => void;
  setWorkspaceId: (id: string) => void;
  setAuthSession: (token: string, user: User) => void;
  logout: () => void;
  refreshWorkspaces: () => Promise<void>;
}

const EnterpriseContext = createContext<EnterpriseContextValue | null>(null);

export function EnterpriseProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem('aether_token'));
  const [user, setUser] = useState<User | null>(null);
  const [workspaceId, setWorkspaceIdState] = useState<string>(
    () => localStorage.getItem('aether_workspace_id') || 'default'
  );
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [locale, setLocaleState] = useState<Locale>(
    () => (localStorage.getItem('aether_locale') as Locale) || 'en'
  );

  const setLocale = (loc: Locale) => {
    localStorage.setItem('aether_locale', loc);
    setLocaleState(loc);
  };

  const setWorkspaceId = (id: string) => {
    localStorage.setItem('aether_workspace_id', id);
    setWorkspaceIdState(id);
  };

  const setAuthSession = (newToken: string, newUser: User) => {
    localStorage.setItem('aether_token', newToken);
    setToken(newToken);
    setUser(newUser);
  };

  const logout = () => {
    localStorage.removeItem('aether_token');
    setToken(null);
    setUser(null);
  };

  const refreshWorkspaces = async () => {
    try {
      const ws = await getWorkspaces();
      setWorkspaces(ws);
    } catch {
      setWorkspaces([{ id: 'default', name: 'Default Workspace', slug: 'default' }]);
    }
  };

  useEffect(() => {
    if (token) {
      getMe()
        .then(setUser)
        .catch(() => {
          localStorage.removeItem('aether_token');
          setToken(null);
          setUser(null);
        });
    }
    refreshWorkspaces();
  }, [token]);

  return (
    <EnterpriseContext.Provider
      value={{
        user,
        token,
        workspaceId,
        workspaces,
        locale,
        setLocale,
        setWorkspaceId,
        setAuthSession,
        logout,
        refreshWorkspaces,
      }}
    >
      {children}
    </EnterpriseContext.Provider>
  );
}

export function useEnterprise() {
  const ctx = useContext(EnterpriseContext);
  if (!ctx) throw new Error('useEnterprise must be used within EnterpriseProvider');
  return ctx;
}
