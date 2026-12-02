import type { ReactNode } from 'react';
import { ChevronRight, LogOut, Moon, Sun, Users } from 'lucide-react';
import type { AuthSession, GeoProject } from '../api/types';
import { projectTabs, roleLabels, type GeoTab, type ShellView } from './navigation';

interface AppShellProps {
  session: AuthSession;
  projects: GeoProject[];
  activeProject: GeoProject | null;
  view: ShellView;
  theme: 'dark' | 'light';
  onToggleTheme: () => void;
  onSelectProject: (projectId: string) => void;
  onNavigate: (view: ShellView) => void;
  onLogout: () => void;
  children: ReactNode;
}

export default function AppShell({
  session,
  projects,
  activeProject,
  view,
  theme,
  onToggleTheme,
  onSelectProject,
  onNavigate,
  onLogout,
  children,
}: AppShellProps) {
  const { user, organization } = session;
  const remainingQuota = Math.max(
    0,
    organization.monthly_probe_quota - organization.monthly_probe_used
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-bar">
          <div className="brand-mark">G</div>
          <div className="brand-meta">
            <strong>智媒 GEO · 医美企业版</strong>
            <span>{organization.name}</span>
          </div>
        </div>

        <div className="topbar-right">
          <span className="quota-pill">
            本月剩余监测额度：{remainingQuota} / {organization.monthly_probe_quota}
          </span>
          <span className="badge accent">
            {user.full_name} · {roleLabels[user.role] || user.role}
          </span>
          {user.role === 'org_admin' && (
            <button
              type="button"
              className="btn"
              onClick={() => onNavigate('members')}
            >
              <Users size={15} />
              企业席位 ({organization.active_seats}/{organization.max_seats})
            </button>
          )}
          <button
            type="button"
            className="btn"
            aria-label="切换深浅主题"
            onClick={onToggleTheme}
          >
            {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            {theme === 'dark' ? '浅色' : '深色'}
          </button>
          <button type="button" className="btn" onClick={onLogout}>
            <LogOut size={15} />
            退出
          </button>
        </div>
      </header>

      <div className="workspace-subbar">
        <nav className="breadcrumbs" aria-label="当前位置">
          <button
            type="button"
            className="link-btn"
            onClick={() => onNavigate('projects')}
          >
            院区与项目管理
          </button>
          {view === 'members' && (
            <>
              <ChevronRight size={14} />
              <span>企业账号与席位管理</span>
            </>
          )}
          {view !== 'projects' && view !== 'members' && activeProject && (
            <>
              <ChevronRight size={14} />
              <span>
                {activeProject.city ? `${activeProject.city} · ` : ''}
                {activeProject.name}
              </span>
              <ChevronRight size={14} />
              <span>
                {projectTabs.find((t) => t.id === (view as GeoTab))?.label}
              </span>
            </>
          )}
        </nav>

        {projects.length > 0 && (
          <select
            aria-label="切换院区项目"
            value={activeProject?.id || ''}
            onChange={(e) => onSelectProject(e.target.value)}
            style={{
              padding: '6px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border)',
              background: 'var(--surface)',
            }}
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.city ? `[${p.city}] ` : ''}
                {p.name}
              </option>
            ))}
          </select>
        )}
      </div>

      {activeProject && view !== 'members' && (
        <div className="tabs-row" role="tablist" aria-label="GEO 项目功能标签">
          {projectTabs.map((tab) => {
            const Icon = tab.icon;
            const active = view === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                className={`tab-btn ${active ? 'active' : ''}`}
                onClick={() => onNavigate(tab.id)}
              >
                <Icon size={15} />
                {tab.label}
              </button>
            );
          })}
        </div>
      )}

      <main className="main-container">{children}</main>
    </div>
  );
}
