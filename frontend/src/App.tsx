import { useCallback, useEffect, useState } from 'react';
import { api, getStoredToken, setStoredToken } from './api/client';
import type { AuthSession, GeoProject } from './api/types';
import AppShell from './app/AppShell';
import type { ShellView } from './app/navigation';
import LoginPage from './features/auth/LoginPage';
import OrgMembersPage from './features/auth/OrgMembersPage';
import ContentPage from './features/geo/content/ContentPage';
import KnowledgePage from './features/geo/knowledge/KnowledgePage';
import MonitorPage from './features/geo/monitor/MonitorPage';
import ProjectOverviewPage from './features/geo/projects/ProjectOverviewPage';
import ProjectsPage from './features/geo/projects/ProjectsPage';
import ReportsPage from './features/geo/reports/ReportsPage';
import OptimizePage from './features/geo/workflow/OptimizePage';
import { FloatingToast } from './shared/geoComponents';
import { GeoStoreProvider } from './shared/geoStore';

const THEME_KEY = 'zhimei_geo_theme';
const VALID_VIEWS: ShellView[] = [
  'projects',
  'members',
  'overview',
  'knowledge',
  'monitor',
  'optimize',
  'content',
  'reports',
];

function parseHash(): { view: ShellView; projectId: string } {
  const raw = window.location.hash.replace(/^#\/?/, '');
  const [path, query = ''] = raw.split('?');
  const params = new URLSearchParams(query);
  const view = VALID_VIEWS.includes(path as ShellView) ? (path as ShellView) : 'projects';
  return { view, projectId: params.get('project') || '' };
}

function writeHash(view: ShellView, projectId: string) {
  const next = projectId && view !== 'projects' && view !== 'members'
    ? `#/${view}?project=${encodeURIComponent(projectId)}`
    : `#/${view}`;
  if (window.location.hash !== next) {
    window.history.replaceState(null, '', next);
  }
}

export default function App() {
  const initialRoute = parseHash();
  const [theme, setTheme] = useState<'dark' | 'light'>(() =>
    localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark'
  );
  const [session, setSession] = useState<AuthSession | null>(null);
  const [booting, setBooting] = useState(true);
  const [projects, setProjects] = useState<GeoProject[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>(initialRoute.projectId);
  const [view, setView] = useState<ShellView>(initialRoute.view);
  const [toast, setToast] = useState('');

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  useEffect(() => {
    const onHashChange = () => {
      const parsed = parseHash();
      setView(parsed.view);
      if (parsed.projectId) setActiveProjectId(parsed.projectId);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const navigate = useCallback(
    (nextView: ShellView, nextProjectId?: string) => {
      const pid = nextProjectId ?? activeProjectId;
      setView(nextView);
      if (nextProjectId !== undefined) setActiveProjectId(nextProjectId);
      writeHash(nextView, pid);
      window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
    },
    [activeProjectId]
  );

  const loadWorkspace = useCallback(async () => {
    const [me, list] = await Promise.all([api.me(), api.listProjects()]);
    setSession(me);
    setProjects(list);
    setActiveProjectId((prev) =>
      prev && list.some((p) => p.id === prev) ? prev : list[0]?.id || ''
    );
  }, []);

  useEffect(() => {
    if (!getStoredToken()) {
      setBooting(false);
      return;
    }
    loadWorkspace()
      .catch(() => {
        setStoredToken(null);
        setSession(null);
      })
      .finally(() => setBooting(false));
  }, [loadWorkspace]);

  const handleLoginSuccess = (nextSession: AuthSession) => {
    setSession(nextSession);
    void loadWorkspace();
  };

  const handleLogout = () => {
    setStoredToken(null);
    setSession(null);
    setProjects([]);
    setActiveProjectId('');
    navigate('projects', '');
  };

  if (booting) {
    return (
      <div className="login-shell">
        <div className="muted">正在加载智媒 GEO 企业工作台...</div>
      </div>
    );
  }

  if (!session) {
    return <LoginPage onSuccess={handleLoginSuccess} />;
  }

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;
  const canCreateProject =
    session.user.role === 'org_admin' || session.user.role === 'operator';

  const renderContent = () => {
    if (view === 'members') {
      return <OrgMembersPage onMembersChanged={() => void loadWorkspace()} />;
    }
    if (view === 'projects' || !activeProject) {
      return (
        <ProjectsPage
          projects={projects}
          canCreate={canCreateProject}
          onOpenProject={(projectId) => navigate('overview', projectId)}
          onCreated={(created) => {
            setProjects((prev) => [created, ...prev]);
            navigate('overview', created.id);
          }}
          onUpdated={(updated) => {
            setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
          }}
        />
      );
    }
    if (view === 'overview') {
      return <ProjectOverviewPage project={activeProject} onNavigate={navigate} />;
    }
    if (view === 'knowledge') {
      return <KnowledgePage project={activeProject} userRole={session.user.role} />;
    }
    if (view === 'monitor') {
      return (
        <MonitorPage
          project={activeProject}
          onNavigate={navigate}
          onQuotaChanged={() => void loadWorkspace()}
        />
      );
    }
    if (view === 'optimize') {
      return <OptimizePage project={activeProject} onNavigate={navigate} />;
    }
    if (view === 'content') {
      return <ContentPage project={activeProject} userRole={session.user.role} />;
    }
    return <ReportsPage project={activeProject} />;
  };

  return (
    <GeoStoreProvider notify={setToast}>
      <AppShell
        session={session}
        projects={projects}
        activeProject={activeProject}
        view={view}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onSelectProject={(projectId) => {
          const nextView = view === 'projects' || view === 'members' ? 'overview' : view;
          navigate(nextView, projectId);
        }}
        onNavigate={(nextView) => navigate(nextView)}
        onLogout={handleLogout}
      >
        {renderContent()}
      </AppShell>
      <FloatingToast message={toast} onClose={() => setToast('')} />
    </GeoStoreProvider>
  );
}
