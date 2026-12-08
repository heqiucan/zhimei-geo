export interface StudioChannel {
  id: string;
  label: string;
  short: string;
  desc: string;
  templateType: string;
}

export const STUDIO_CHANNELS: StudioChannel[] = [
  {
    id: 'official_web',
    label: '官网深度决策页',
    short: '官网',
    desc: '结构化 FAQ + Schema 友好，主攻 AI 权威引用',
    templateType: 'pdp_decision',
  },
  {
    id: 'wechat_mp',
    label: '微信公众号科普长文',
    short: '公众号',
    desc: '分步科普 + 适用边界 + 广审声明',
    templateType: 'compare_matrix',
  },
  {
    id: 'zhihu',
    label: '知乎专业问答',
    short: '知乎',
    desc: '机构/医生视角客观答疑，高权重检索信源',
    templateType: 'pdp_decision',
  },
  {
    id: 'xiaohongshu',
    label: '小红书合规图文',
    short: '小红书',
    desc: '短段落 + 避坑清单 + 禁忌提示',
    templateType: 'risk_checklist',
  },
  {
    id: 'doctor_video',
    label: '医生短视频口播',
    short: '短视频',
    desc: '60 秒分镜脚本：引入 → 验真 → 面诊提示',
    templateType: 'risk_checklist',
  },
];

const EXTRA_LABELS: Record<string, string> = {
  wechat_oa: '公众号',
  douyin_toutiao: '短视频',
};

const TEMPLATE_LABELS: Record<string, string> = {
  pdp_decision: '决策页',
  compare_matrix: '对比矩阵',
  risk_checklist: '避坑清单',
};

export function channelShort(id: string): string {
  return STUDIO_CHANNELS.find((c) => c.id === id)?.short || EXTRA_LABELS[id] || id;
}

export function templateLabel(id: string): string {
  return TEMPLATE_LABELS[id] || id;
}

export const PUBLISH_CHANNELS: { id: string; label: string }[] = [
  { id: 'official_web', label: '官网' },
  { id: 'wechat_oa', label: '微信公众号' },
  { id: 'zhihu', label: '知乎' },
  { id: 'xiaohongshu', label: '小红书' },
  { id: 'douyin_toutiao', label: '抖音 / 头条' },
];
