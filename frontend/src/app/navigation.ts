import {
  BarChart3,
  Bot,
  Building2,
  CalendarClock,
  Database,
  FileCheck2,
  LayoutDashboard,
  ListChecks,
  ScanSearch,
  Sparkles,
  type LucideIcon,
} from 'lucide-react';

export type GeoTab =
  | 'overview'
  | 'monitor'
  | 'monitor_evidence'
  | 'monitor_schedules'
  | 'knowledge'
  | 'optimize'
  | 'content_studio'
  | 'content'
  | 'reports';

export type ShellView = 'projects' | 'members' | GeoTab;

export interface SidebarNavItem {
  id: ShellView;
  label: string;
  ownerLine: 'A 线' | 'B 线' | '公共';
  icon: LucideIcon;
  requiresProject?: boolean;
}

export interface SidebarGroup {
  id: string;
  label: string;
  items: SidebarNavItem[];
}

export const sidebarGroups: SidebarGroup[] = [
  {
    id: 'monitor_insight',
    label: '监测与洞察',
    items: [
      { id: 'overview', label: '品牌可见度总览', ownerLine: 'A 线', icon: LayoutDashboard, requiresProject: true },
      { id: 'monitor', label: '问题库与得分', ownerLine: 'A 线', icon: ListChecks, requiresProject: true },
      { id: 'monitor_evidence', label: '回答与信源记录', ownerLine: 'A 线', icon: ScanSearch, requiresProject: true },
      { id: 'monitor_schedules', label: '定时巡检计划', ownerLine: 'A 线', icon: CalendarClock, requiresProject: true },
    ],
  },
  {
    id: 'ground_truth',
    label: '权威事实底座',
    items: [
      { id: 'knowledge', label: '权威事实库', ownerLine: 'A 线', icon: Database, requiresProject: true },
    ],
  },
  {
    id: 'optimize_create',
    label: '智能优化与创作',
    items: [
      { id: 'optimize', label: '诊断与优化', ownerLine: 'B 线', icon: Bot, requiresProject: true },
      { id: 'content_studio', label: 'AI 合规创作台', ownerLine: 'B 线', icon: Sparkles, requiresProject: true },
      { id: 'content', label: '内容审校与发布', ownerLine: 'B 线', icon: FileCheck2, requiresProject: true },
    ],
  },
  {
    id: 'report_admin',
    label: '复盘与管理',
    items: [
      { id: 'reports', label: '效果报告与对比', ownerLine: 'B 线', icon: BarChart3, requiresProject: true },
      { id: 'projects', label: '院区与席位管理', ownerLine: 'B 线', icon: Building2, requiresProject: false },
    ],
  },
];

export const allSidebarItems: SidebarNavItem[] = sidebarGroups.flatMap((g) => g.items);

export function getViewLabel(view: ShellView): string {
  if (view === 'members') return '企业账号与席位管理';
  return allSidebarItems.find((item) => item.id === view)?.label || '院区与项目管理';
}

export const roleLabels: Record<string, string> = {
  org_admin: '集团管理员',
  operator: 'GEO 运营',
  compliance_reviewer: '医务/法务合规员',
  viewer: '高管只读',
};
