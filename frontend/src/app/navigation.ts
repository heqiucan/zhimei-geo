import {
  BarChart3,
  Bot,
  Database,
  FileCheck2,
  FolderKanban,
  ScanSearch,
  type LucideIcon,
} from 'lucide-react';

export type GeoTab =
  | 'overview'
  | 'knowledge'
  | 'monitor'
  | 'optimize'
  | 'content'
  | 'reports';

export type ShellView = 'projects' | 'members' | GeoTab;

export interface TabDefinition {
  id: GeoTab;
  label: string;
  ownerLine: 'A 线' | 'B 线';
  icon: LucideIcon;
}

export const projectTabs: TabDefinition[] = [
  { id: 'overview', label: '项目总览', ownerLine: 'A 线', icon: FolderKanban },
  { id: 'knowledge', label: '权威事实库', ownerLine: 'B 线', icon: Database },
  { id: 'monitor', label: '问题监测', ownerLine: 'A 线', icon: ScanSearch },
  { id: 'optimize', label: '诊断优化', ownerLine: 'B 线', icon: Bot },
  { id: 'content', label: '内容管理', ownerLine: 'B 线', icon: FileCheck2 },
  { id: 'reports', label: '效果报告', ownerLine: 'A 线', icon: BarChart3 },
];

export const roleLabels: Record<string, string> = {
  org_admin: '集团管理员',
  operator: 'GEO 运营',
  compliance_reviewer: '医务/法务合规员',
  viewer: '高管只读',
};
