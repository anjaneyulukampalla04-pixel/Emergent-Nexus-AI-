/**
 * Lightweight i18n localization dictionary (Phase 4).
 * Supports English (en), Spanish (es), and French (fr) navigation & core labels.
 */

export type Locale = 'en' | 'es' | 'fr';

const DICTIONARY: Record<Locale, Record<string, string>> = {
  en: {
    dashboard: 'Dashboard',
    orchestration: 'Orchestration',
    deliverables: 'Deliverables',
    knowledge: 'Knowledge Hub',
    agentops: 'AgentOps',
    marketplace: 'Marketplace',
    domains: 'Domain Suite',
    enterprise: 'Enterprise',
    singleTask: 'Single Task',
    notifications: 'Notifications',
    signIn: 'Sign In',
    signOut: 'Sign Out',
    workspace: 'Workspace',
  },
  es: {
    dashboard: 'Panel',
    orchestration: 'Orquestación',
    deliverables: 'Entregables',
    knowledge: 'Conocimiento',
    agentops: 'AgentOps',
    marketplace: 'Mercado',
    enterprise: 'Empresa',
    singleTask: 'Tarea Única',
    notifications: 'Notificaciones',
    signIn: 'Iniciar Sesión',
    signOut: 'Cerrar Sesión',
    workspace: 'Espacio',
  },
  fr: {
    dashboard: 'Tableau',
    orchestration: 'Orchestration',
    deliverables: 'Livrables',
    knowledge: 'Connaissances',
    agentops: 'AgentOps',
    marketplace: 'Catalogue',
    enterprise: 'Entreprise',
    singleTask: 'Tâche Simple',
    notifications: 'Notifications',
    signIn: 'Connexion',
    signOut: 'Déconnexion',
    workspace: 'Espace',
  },
};

export function t(locale: Locale, key: string): string {
  return DICTIONARY[locale]?.[key] ?? DICTIONARY.en[key] ?? key;
}
