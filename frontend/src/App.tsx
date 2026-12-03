import { useCallback, useEffect, useState } from 'react';
import { Building2, Users } from 'lucide-react';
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
import { SubTabBar } from './shared/geoCharts';
import { GeoStoreProvider } from './shared/geoStore';

const THEME_KEY = 'zhimei_geo_theme';
const RETURN_URL_KEY = 'zhimei_geo_return_url';

const VALID_VIEWS: ShellView[] = [
  'projects',
  'members',
  'overview',
  'knowledge',
  'monitor',
  'monitor_evidence',
  'monitor_schedules',
  'optimize',
  'content_studio',
  'content',
  'reports',
];

function readHostQueryParams(): {
  themeParam: 'dark' | 'light' | null;
  projectIdParam: string;
  returnUrlParam: string;
} {
  const params = new URLSearchParams(window.location.search);
  const rawTheme = params.get('theme');
  const themeParam = rawTheme === 'dark' || rawTheme === 'light' ? rawTheme : null;
  const projectIdParam = params.get('project_id') || params.get('project') || '';
  const rawReturn = params.get('return_url') || '';
  const safeReturn = /^https?:\/\/|^\//.test(rawReturn) ? rawReturn : '';
  if (safeReturn) {
    sessionStorage.setItem(RETURN_URL_KEY, safeReturn);
  }
  return {
    themeParam,
    projectIdParam,
    returnUrlParam: safeReturn || sessionStorage.getItem(RETURN_URL_KEY) || '',
  };
}

function parseHash(): { view: ShellView; projectId: string; hasExplicitView: boolean } {
  const raw = window.location.hash.replace(/^#\/?/, '');
  const [path, query = ''] = raw.split('?');
  const params = new URLSearchParams(query);
  const valid = VALID_VIEWS.includes(path as ShellView);
  return {
    view: valid ? (path as ShellView) : 'overview',
    projectId: params.get('project') || '',
    hasExplicitView: valid,
  };
}

function writeHash(view: ShellView, projectId: string) {
  const next =
    projectId && view !== 'projects' && view !== 'members'
      ? `#/${view}?project=${encodeURIComponent(projectId)}`
      : `#/${view}`;
  if (window.location.hash !== next) {
    window.history.replaceState(null, '', next);
  }
}

export default function App() {
  const hostParams = readHostQueryParams();
  const initialRoute = parseHash();

  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    if (hostParams.themeParam) return hostParams.themeParam;
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
    return 'light';
  });
  const [session, setSession] = useState<AuthSession | null>(null);
  const [booting, setBooting] = useState(true);
  const [projects, setProjects] = useState<GeoProject[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>(
    initialRoute.projectId || hostParams.projectIdParam
  );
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
    if (getStoredToken()) {
      loadWorkspace()
        .catch(() => {
          setStoredToken(null);
          setSession(null);
        })
        .finally(() => setBooting(false));
      return;
    }

    // Only auto-enter fictional showcase when backend explicitly runs in APP_ENV=share_preview.
    api
      .health()
      .then(async (h) => {
        if (!h.share_preview) return;
        const guest = await api.shareGuestLogin();
        setStoredToken(guest.access_token);
        const [me, list] = await Promise.all([api.me(), api.listProjects()]);
        setSession(me);
        setProjects(list);
        const firstId = list[0]?.id || '';
        setActiveProjectId((prev) => (prev && list.some((p) => p.id === prev) ? prev : firstId));
        if (firstId && window.location.hash === '') {
          setView('overview');
          writeHash('overview', firstId);
        }
      })
      .catch(() => {
        setStoredToken(null);
        setSession(null);
      })
      .finally(() => setBooting(false));
  }, [loadWorkspace]);

  const handleLoginSuccess = (nextSession: AuthSession) => {
    setSession(nextSession);
    void loadWorkspace().then(() => {
      if (!initialRoute.hasExplicitView) {
        setView('overview');
      }
    });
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
        <div className="muted">正在加载智媒 GEO 医美企业工作台...</div>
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
    if (view === 'projects' || view === 'members' || !activeProject) {
      const adminTab: 'projects' | 'members' =
        view === 'members' && session.user.role === 'org_admin' ? 'members' : 'projects';
      return (
        <>
          <section className="card">
            <div className="section-head" style={{ marginBottom: session.user.role === 'org_admin' ? 14 : 0 }}>
              <div>
                <h2>院区与企业席位管理</h2>
                <p className="muted" style={{ margin: '6px 0 0' }}>
                  统一管理集团旗下各城市院区 GEO 项目、品牌词/医生/竞品词典及企业成员席位权限。
                </p>
              </div>
              <span className="badge">
                已用席位 {session.organization.active_seats} / {session.organization.max_seats}
              </span>
            </div>
            {session.user.role === 'org_admin' && (
              <SubTabBar<'projects' | 'members'>
                active={adminTab}
                onChange={(next) => navigate(next)}
                items={[
                  {
                    id: 'projects',
                    label: '集团院区项目',
                    count: projects.length,
                    icon: <Building2 size={14} />,
                  },
                  {
                    id: 'members',
                    label: '企业成员与席位',
                    count: `${session.organization.active_seats}/${session.organization.max_seats}`,
                    icon: <Users size={14} />,
                  },
                ]}
              />
            )}
          </section>

          {adminTab === 'members' ? (
            <OrgMembersPage onMembersChanged={() => void loadWorkspace()} />
          ) : (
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
          )}
        </>
      );
    }
    if (view === 'overview') {
      return <ProjectOverviewPage project={activeProject} onNavigate={navigate} />;
    }
    if (view === 'knowledge') {
      return <KnowledgePage project={activeProject} userRole={session.user.role} />;
    }
    if (view === 'monitor' || view === 'monitor_evidence' || view === 'monitor_schedules') {
      const monitorSection =
        view === 'monitor_evidence'
          ? 'evidence'
          : view === 'monitor_schedules'
            ? 'schedules'
            : 'questions';
      return (
        <MonitorPage
          project={activeProject}
          section={monitorSection}
          onNavigate={navigate}
          onQuotaChanged={() => void loadWorkspace()}
        />
      );
    }
    if (view === 'optimize') {
      return <OptimizePage project={activeProject} onNavigate={navigate} />;
    }
    if (view === 'content_studio' || view === 'content') {
      return (
        <ContentPage
          project={activeProject}
          userRole={session.user.role}
          section={view === 'content_studio' ? 'studio' : 'review'}
          onNavigate={navigate}
        />
      );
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
        returnUrl={hostParams.returnUrlParam}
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
