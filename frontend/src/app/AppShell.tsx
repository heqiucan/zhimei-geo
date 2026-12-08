import { useEffect, useState, type ReactNode } from 'react';
import {
  ArrowLeft,
  ChevronRight,
  LogOut,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
} from 'lucide-react';
import type { AuthSession, GeoProject } from '../api/types';
import { getViewLabel, roleLabels, sidebarGroups, type ShellView } from './navigation';
import './dev-chip.css';

const SIDEBAR_COLLAPSE_KEY = 'zhimei_geo_sidebar_collapsed';

interface AppShellProps {
  session: AuthSession;
  projects: GeoProject[];
  activeProject: GeoProject | null;
  view: ShellView;
  theme: 'dark' | 'light';
  returnUrl?: string;
  devDbNote?: string;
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
  returnUrl,
  devDbNote,
  onToggleTheme,
  onSelectProject,
  onNavigate,
  onLogout,
  children,
}: AppShellProps) {
  const { user, organization } = session;
  const [collapsed, setCollapsed] = useState<boolean>(
    () => localStorage.getItem(SIDEBAR_COLLAPSE_KEY) === '1'
  );

  useEffect(() => {
    localStorage.setItem(SIDEBAR_COLLAPSE_KEY, collapsed ? '1' : '0');
  }, [collapsed]);

  const remainingQuota = Math.max(
    0,
    organization.monthly_probe_quota - organization.monthly_probe_used
  );

  const handleBackToHub = () => {
    if (returnUrl) {
      window.location.href = returnUrl;
      return;
    }
    onNavigate('projects');
  };

  return (
    <div className="geo-layout zhimei-geo-root">
      {/* Plan B Single-Column Collapsible Left Sidebar */}
      <aside className={`geo-sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="医美 GEO 主导航">
        <div className="geo-sidebar-top">
          <button
            type="button"
            className="geo-back-hub"
            title={returnUrl ? '返回智媒 GEO 总台' : '返回院区与项目大厅'}
            onClick={handleBackToHub}
          >
            <ArrowLeft size={14} />
            {!collapsed && <span>{returnUrl ? '返回智媒 GEO' : '返回项目大厅'}</span>}
          </button>

          <div className="brand-bar" style={{ justifyContent: collapsed ? 'center' : 'flex-start' }}>
            <div className="brand-mark">G</div>
            {!collapsed && (
              <div className="brand-meta" style={{ minWidth: 0 }}>
                <strong style={{ whiteSpace: 'nowrap' }}>智媒 GEO · 医美版</strong>
                <span
                  style={{
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {organization.name}
                </span>
              </div>
            )}
          </div>

          {!collapsed && projects.length > 0 && (
            <select
              aria-label="切换院区项目"
              className="geo-project-select"
              value={activeProject?.id || ''}
              onChange={(e) => onSelectProject(e.target.value)}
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

        <nav className="geo-sidebar-nav" role="navigation">
          {sidebarGroups.map((group) => (
            <div key={group.id} className="geo-nav-group">
              {!collapsed && <div className="geo-nav-group-label">{group.label}</div>}
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive =
                  view === item.id || (item.id === 'projects' && view === 'members');
                const disabled = Boolean(item.requiresProject && !activeProject);
                return (
                  <button
                    key={item.id}
                    type="button"
                    disabled={disabled}
                    title={collapsed ? item.label : undefined}
                    aria-current={isActive ? 'page' : undefined}
                    className={`geo-nav-item ${isActive ? 'active' : ''}`}
                    onClick={() => onNavigate(item.id)}
                  >
                    <Icon size={16} />
                    {!collapsed && <span>{item.label}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="geo-sidebar-foot">
          <button
            type="button"
            className="geo-collapse-btn"
            aria-label={collapsed ? '展开左侧导航栏' : '收起左侧导航栏'}
            title={collapsed ? '展开侧栏' : '收起侧栏'}
            onClick={() => setCollapsed((c) => !c)}
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            {!collapsed && <span>收起侧栏</span>}
          </button>
        </div>
      </aside>

      {/* Right Main Column: Slim Top Utility Bar + Workspace Canvas */}
      <div className="geo-content-col">
        <header className="geo-topbar">
          <nav className="breadcrumbs" aria-label="当前位置">
            {activeProject && view !== 'projects' && view !== 'members' ? (
              <>
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => onNavigate('overview')}
                >
                  {activeProject.city ? `${activeProject.city} · ` : ''}
                  {activeProject.name}
                </button>
                <ChevronRight size={14} />
                <strong style={{ color: 'var(--text)', fontWeight: 600 }}>
                  {getViewLabel(view)}
                </strong>
              </>
            ) : (
              <strong style={{ color: 'var(--text)', fontWeight: 600 }}>
                {getViewLabel(view)}
              </strong>
            )}
          </nav>

          <div className="topbar-right" style={{ flexWrap: 'nowrap', flexShrink: 0 }}>
            {devDbNote && (
              <span className="dev-chip" title={`${devDbNote}（配置 .env 并启动 PostgreSQL 后重启即可切回正式库）`}>
                <i />
                DEV · SQLite
              </span>
            )}
            <span className="quota-pill" style={{ whiteSpace: 'nowrap' }}>
              剩余监测额度：{remainingQuota} / {organization.monthly_probe_quota}
            </span>
            <button
              type="button"
              className="btn"
              style={{ whiteSpace: 'nowrap' }}
              aria-label="切换深浅主题"
              onClick={onToggleTheme}
            >
              {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
              {theme === 'dark' ? '浅色' : '深色'}
            </button>
            <span className="badge accent" style={{ whiteSpace: 'nowrap' }}>
              {user.full_name} · {roleLabels[user.role] || user.role}
            </span>
            <button type="button" className="btn" style={{ whiteSpace: 'nowrap' }} onClick={onLogout} title="退出登录">
              <LogOut size={14} />
              退出
            </button>
          </div>
        </header>

        <main className={`main-container ${view === 'content_studio' || view === 'content' ? 'wide' : ''}`}>
          {children}
        </main>
      </div>
    </div>
  );
}
