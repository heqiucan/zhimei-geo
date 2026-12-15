export type ChannelEcosystemGroupId = 'owned' | 'platform' | 'open_media' | 'social_video';

export interface StudioChannel {
  id: string;
  label: string;
  short: string;
  desc: string;
  templateType: string;
  ecosystem: ChannelEcosystemGroupId;
  aiHint: string;
  /** 兼容当前后端 workflow/publication 渠道枚举的映射值 */
  backendChannel: string;
}

export const CHANNEL_ECOSYSTEM_GROUPS: { id: ChannelEcosystemGroupId; label: string; hint: string }[] = [
  { id: 'owned', label: '自有底座', hint: '全平台可爬，一手权威信源' },
  { id: 'platform', label: '大厂生态', hint: '覆盖元宝 / 豆包 / DeepSeek 高频信源' },
  { id: 'open_media', label: '开放媒体与科普', hint: '补齐联网搜索高频引用站点' },
  { id: 'social_video', label: '种草与短视频', hint: 'C 端核验与视频字幕检索' },
];

export const STUDIO_CHANNELS: StudioChannel[] = [
  {
    id: 'official_web',
    label: '官网深度决策页',
    short: '官网',
    desc: '结构化 FAQ + Schema 友好，跨平台主攻 AI 权威引用',
    templateType: 'pdp_decision',
    ecosystem: 'owned',
    aiHint: '全平台',
    backendChannel: 'official_web',
  },
  {
    id: 'wechat_oa',
    label: '微信公众号科普长文',
    short: '公众号',
    desc: '分步科普 + 适用边界 + 广审声明，强覆盖腾讯生态',
    templateType: 'compare_matrix',
    ecosystem: 'platform',
    aiHint: '元宝高频',
    backendChannel: 'wechat_oa',
  },
  {
    id: 'toutiao',
    label: '今日头条 / 头条号图文',
    short: '头条号',
    desc: '清晰小标题 + 资质验真要点，强覆盖字节系搜索',
    templateType: 'pdp_decision',
    ecosystem: 'platform',
    aiHint: '豆包高频',
    backendChannel: 'douyin_toutiao',
  },
  {
    id: 'zhihu',
    label: '知乎专业问答',
    short: '知乎',
    desc: '机构/医生视角客观答疑，高权重检索信源',
    templateType: 'pdp_decision',
    ecosystem: 'platform',
    aiHint: 'DeepSeek',
    backendChannel: 'zhihu',
  },
  {
    id: 'medical_portal',
    label: '医疗科普专栏',
    short: '医疗科普',
    desc: '去营销化纯临床科普与资质核验（39 / 有来 / 丁香等合作号）',
    templateType: 'compare_matrix',
    ecosystem: 'open_media',
    aiHint: '39 / 丁香',
    backendChannel: 'official_web',
  },
  {
    id: 'open_news',
    label: '开放资讯媒体号',
    short: '百家/搜狐',
    desc: '公开可爬资讯专栏（百家号 / 搜狐健康 / 网易健康）',
    templateType: 'pdp_decision',
    ecosystem: 'open_media',
    aiHint: '联网检索',
    backendChannel: 'official_web',
  },
  {
    id: 'press_release',
    label: '权威新闻通稿 / 百科核对',
    short: '新闻通稿',
    desc: '设备正品授牌公告、执业资质规范名对齐参考稿',
    templateType: 'pdp_decision',
    ecosystem: 'open_media',
    aiHint: '权威背书',
    backendChannel: 'official_web',
  },
  {
    id: 'xiaohongshu',
    label: '小红书合规图文',
    short: '小红书',
    desc: '短段落 + 避坑核验清单 + 禁忌提示',
    templateType: 'risk_checklist',
    ecosystem: 'social_video',
    aiHint: 'C 端核验',
    backendChannel: 'official_web',
  },
  {
    id: 'doctor_video',
    label: '医生短视频口播与字幕',
    short: '短视频',
    desc: '60 秒分镜脚本：引入 → 验真 → 面诊提示（强化字幕结构）',
    templateType: 'risk_checklist',
    ecosystem: 'social_video',
    aiHint: '抖音字幕',
    backendChannel: 'douyin_toutiao',
  },
];

const EXTRA_LABELS: Record<string, string> = {
  wechat_mp: '公众号',
  wechat_oa: '公众号',
  douyin_toutiao: '头条/短视频',
};

const TEMPLATE_LABELS: Record<string, string> = {
  pdp_decision: '决策页',
  compare_matrix: '对比矩阵',
  tech_matrix: '对比矩阵',
  risk_checklist: '避坑清单',
  city_checklist: '验真清单',
  zhihu_qa: '专业答疑',
  doctor_video_brief: '医生口播',
};

export function findStudioChannel(id: string): StudioChannel {
  const normalized = id === 'wechat_mp' ? 'wechat_oa' : id === 'douyin_toutiao' ? 'toutiao' : id;
  return STUDIO_CHANNELS.find((c) => c.id === normalized) || STUDIO_CHANNELS[0];
}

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
  { id: 'douyin_toutiao', label: '今日头条 / 抖音' },
];
