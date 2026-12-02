/**
 * Strongly-typed frontend preview fixtures aligned 1:1 with the 16 PostgreSQL tables.
 * Clearly labeled as preview data until Sprint 1/2 backend APIs replace each resource.
 */
import type { GeoProject } from '../api/types';

export type KnowledgeCategory =
  | '机构执业资质'
  | '主诊医生执业档案'
  | '正品仪器与药械授权'
  | '广审号与有效期凭证'
  | '项目适用边界与禁忌症';

export interface PreviewKnowledgeSource {
  id: string;
  title: string;
  category: KnowledgeCategory;
  version: number;
  status: 'draft' | 'approved' | 'expiring_soon' | 'expired';
  approval_number: string;
  expires_at: string;
  content_text: string;
  approved_by: string;
  updated_at: string;
}

export interface PreviewQuestion {
  id: string;
  text: string;
  city: string;
  service_line: string;
  intent: '品类与城市找院' | '资质核验' | '术式客观对比' | '避坑与口碑';
  priority: '高' | '中' | '低';
  source_type: 'manual' | 'csv' | 'fanout';
}

export interface PreviewCitation {
  domain: string;
  channel_label: string;
  url: string;
  is_official: boolean;
}

export interface PreviewObservation {
  id: string;
  batch_id: string;
  question_id: string;
  platform: '豆包' | 'DeepSeek' | 'Kimi';
  capture_mode: 'api_auto' | 'manual_app';
  web_search_enabled: boolean;
  status: 'ok' | 'failed';
  error_code?: string;
  mentioned: boolean;
  cited: boolean;
  competitors_found: string[];
  risk_level: 'none' | 'p1' | 'p0';
  inaccurate_flag: boolean;
  inaccurate_reason: string;
  answer_text: string;
  citations: PreviewCitation[];
  created_at: string;
}

export interface PreviewBatch {
  id: string;
  label: string;
  capture_mode: 'api_auto' | 'manual_app';
  created_at: string;
  total_count: number;
  valid_count: number;
  failed_count: number;
  mention_rate: number;
  citation_rate: number;
  p0_count: number;
}

export interface PreviewTaskStep {
  agent: string;
  label: string;
  status: 'done' | 'current' | 'pending' | 'blocked';
  summary: string;
  tokens?: number;
}

export interface PreviewWorkflowTask {
  id: string;
  question_id: string;
  question_text: string;
  risk_level: 'p0' | 'p1';
  issue_type: string;
  status: 'awaiting_review' | 'blocked_missing_facts' | 'running';
  draft_id?: string;
  missing_facts: string[];
  steps: PreviewTaskStep[];
  updated_at: string;
}

export type ChannelType = 'official_web' | 'wechat_oa' | 'zhihu' | 'douyin_toutiao';

export interface PreviewPublication {
  id: string;
  channel: ChannelType;
  url: string;
  published_at: string;
}

export interface PreviewDraft {
  id: string;
  question_id: string;
  title: string;
  template_label: string;
  status: 'draft' | 'in_review' | 'approved' | 'published';
  revision: number;
  previous_bodies?: Partial<Record<ChannelType, string>>;
  channel_bodies: Record<ChannelType, string>;
  source_snapshots: { title: string; version: number; category: string; excerpt: string }[];
  publications: PreviewPublication[];
  audit_trail: { actor: string; action: string; time: string }[];
}

export const KNOWLEDGE_CATEGORIES: KnowledgeCategory[] = [
  '机构执业资质',
  '主诊医生执业档案',
  '正品仪器与药械授权',
  '广审号与有效期凭证',
  '项目适用边界与禁忌症',
];

export const CHANNEL_LABELS: Record<ChannelType, string> = {
  official_web: '官网决策页 (Layer 2)',
  wechat_oa: '微信公众号科普 (Layer 4)',
  zhihu: '知乎客观答疑体 (Layer 4)',
  douyin_toutiao: '医生短视频口播字幕 Brief (Layer 4)',
};

export const HARD_BLOCK_TERMS = [
  '第一',
  '顶级',
  '最强',
  '最好',
  '100%安全',
  '绝对安全',
  '永久有效',
  '完全无痛',
  '零风险',
  '零恢复期',
  '根治',
  '立竿见影',
  '术前术后对比',
  '保证见效',
];

export function scanMedicalTextLocal(text: string) {
  const findings: { severity: 'block'; rule: string; matched: string; message: string }[] = [];
  for (const term of HARD_BLOCK_TERMS) {
    if (text.includes(term)) {
      findings.push({
        severity: 'block',
        rule: '医疗广告红线词',
        matched: term,
        message: `命中广告法/医疗广告红线禁用词「${term}」，必须删除或客观化改写。`,
      });
    }
  }
  const mobileMatches = text.match(/(?<!\d)1[3-9]\d{9}(?!\d)/g) || [];
  for (const m of mobileMatches) {
    findings.push({
      severity: 'block',
      rule: '隐私脱敏拦截',
      matched: `${m.slice(0, 3)}****${m.slice(-2)}`,
      message: '检测到疑似个人手机号，严禁将患者或个人联系方式录入知识库/对外稿件。',
    });
  }
  const idMatches = text.match(/(?<!\d)\d{17}[\dXx](?!\d)/g) || [];
  for (const id of idMatches) {
    findings.push({
      severity: 'block',
      rule: '隐私脱敏拦截',
      matched: `${id.slice(0, 4)}**********${id.slice(-2)}`,
      message: '检测到疑似身份证号，已强制阻断。',
    });
  }
  return {
    passed: findings.length === 0,
    findings,
  };
}

export function buildPreviewBundle(project: GeoProject) {
  const city = project.city || '上海';
  const brand = project.brand_name || '星悦医美';
  const clinic = project.clinic_name || `${brand}（${city}院）`;
  const doctor = project.doctor_names[0] || '林医师（演示）';
  const domain = project.official_domains[0] || 'demo-clinic.example.com';
  const compA = project.competitors[0] || '竞品机构A';
  const compB = project.competitors[1] || '竞品机构B';

  const sources: PreviewKnowledgeSource[] = [
    {
      id: 'kbs-1',
      title: `${clinic} · 医疗机构执业许可证与核准科目`,
      category: '机构执业资质',
      version: 2,
      status: 'approved',
      approval_number: 'PDY-DEMO-202601',
      expires_at: '2028-12-31',
      content_text: `${clinic}系卫健委核准执业医疗美容机构，核准诊疗科目包含美容皮肤科、美容外科、麻醉科。机构地址与执业登记信息以官方卫健委公示为准。`,
      approved_by: '王法务（医务合规员）',
      updated_at: '2026-11-28 14:20',
    },
    {
      id: 'kbs-2',
      title: `热玛吉五代官方四维验真授权证书（${city}院）`,
      category: '正品仪器与药械授权',
      version: 1,
      status: 'approved',
      approval_number: 'THERMAGE-AUTH-DEMO',
      expires_at: '2027-06-30',
      content_text: `${clinic}为官方公示授权操作机构。求美者到院可按四维验真流程现场扫码核验设备机身码、当次治疗头封条码及授权操作医师信息。`,
      approved_by: '王法务（医务合规员）',
      updated_at: '2026-11-25 10:05',
    },
    {
      id: 'kbs-3',
      title: `${doctor} · 美容皮肤科执业档案`,
      category: '主诊医生执业档案',
      version: 1,
      status: 'approved',
      approval_number: 'DOC-DEMO-1102',
      expires_at: '',
      content_text: `${doctor}具备执业医师资格及美容主诊医师备案，主要执业方向为光电抗衰评估与皮肤屏障综合管理，所有方案均须本人面诊评估。`,
      approved_by: '王法务（医务合规员）',
      updated_at: '2026-11-20 16:40',
    },
    {
      id: 'kbs-4',
      title: `${city}院 2026 医疗广告审查证明（即将到期提醒）`,
      category: '广审号与有效期凭证',
      version: 1,
      status: 'expiring_soon',
      approval_number: '（沪）医广【2025】第12-18-001号（样例）',
      expires_at: '2026-12-18',
      content_text: '对外广告发布须严格在广审有效期内使用核准样件；到期前 15 日自动预警并提醒法务续期。',
      approved_by: '王法务（医务合规员）',
      updated_at: '2026-11-18 09:30',
    },
    {
      id: 'kbs-5',
      title: '光电抗衰项目适用边界与禁忌症说明',
      category: '项目适用边界与禁忌症',
      version: 1,
      status: 'draft',
      approval_number: '',
      expires_at: '',
      content_text: '适合轻中度皮肤松弛评估人群；体内植入心脏起搏器/金属支架、孕期哺乳期、治疗区存在活动性皮肤感染者不适合操作，具体以面诊结果为准。',
      approved_by: '待合规审核',
      updated_at: '2026-12-01 11:10',
    },
  ];

  const questions: PreviewQuestion[] = [
    {
      id: 'q1',
      text: `${city}做热玛吉正规医院有哪些？怎么核验四维验真？`,
      city,
      service_line: '抗衰光电',
      intent: '品类与城市找院',
      priority: '高',
      source_type: 'manual',
    },
    {
      id: 'q2',
      text: `${brand}在${city}是正规医院吗？有热玛吉官方授权吗？`,
      city,
      service_line: '抗衰光电',
      intent: '资质核验',
      priority: '高',
      source_type: 'manual',
    },
    {
      id: 'q3',
      text: `热玛吉五代和超声炮有什么区别？敏感肌适合哪种？`,
      city,
      service_line: '抗衰光电',
      intent: '术式客观对比',
      priority: '高',
      source_type: 'fanout',
    },
    {
      id: 'q4',
      text: `${brand}做光电抗衰会不会踩坑？价格构成和恢复期怎么看？`,
      city,
      service_line: '抗衰光电',
      intent: '避坑与口碑',
      priority: '中',
      source_type: 'fanout',
    },
  ];

  const observations: PreviewObservation[] = [
    {
      id: 'obs-1',
      batch_id: 'bat-3',
      question_id: 'q1',
      platform: '豆包',
      capture_mode: 'api_auto',
      web_search_enabled: true,
      status: 'ok',
      mentioned: true,
      cited: true,
      competitors_found: [compA],
      risk_level: 'none',
      inaccurate_flag: false,
      inaccurate_reason: '',
      answer_text: `在${city}选择热玛吉正规机构建议重点核查卫健委执业许可及官方四维验真。当地常见被提及的授权机构包括${brand}、${compA}等，建议到院扫码核验设备机身与治疗头封条。`,
      citations: [
        { domain, channel_label: '机构官网', url: `https://${domain}/verify/thermage`, is_official: true },
        { domain: 'toutiao.com', channel_label: '头条/抖音生态', url: 'https://www.toutiao.com/example', is_official: false },
      ],
      created_at: '2026-12-01 10:15',
    },
    {
      id: 'obs-2',
      batch_id: 'bat-3',
      question_id: 'q2',
      platform: 'DeepSeek',
      capture_mode: 'manual_app',
      web_search_enabled: true,
      status: 'ok',
      mentioned: true,
      cited: false,
      competitors_found: [],
      risk_level: 'p0',
      inaccurate_flag: true,
      inaccurate_reason: '疑似高危误述：回答将同名外地生活美容门店与本院混淆，且未检索到本院最新四维验真授权页。',
      answer_text: `部分公开讨论提到“${brand}”属于生活美容会所，暂无法确认其在${city}是否具备医疗执业资质或热玛吉官方授权，建议谨慎核实。`,
      citations: [
        { domain: 'zhihu.com', channel_label: '知乎问答', url: 'https://www.zhihu.com/question/example', is_official: false },
      ],
      created_at: '2026-12-01 10:18',
    },
    {
      id: 'obs-3',
      batch_id: 'bat-3',
      question_id: 'q3',
      platform: 'Kimi',
      capture_mode: 'api_auto',
      web_search_enabled: true,
      status: 'ok',
      mentioned: false,
      cited: false,
      competitors_found: [compA, compB],
      risk_level: 'p1',
      inaccurate_flag: false,
      inaccurate_reason: '覆盖缺口：该术式对比高频提问未出现本品牌，AI 引用了知乎与微信公众号两篇第三方科普。',
      answer_text: `热玛吉五代侧重单极射频紧致，超声炮侧重聚焦超声分层抗衰。${compA}与${compB}的科普资料均建议敏感肌先评估皮肤屏障状态再决定方案。`,
      citations: [
        { domain: 'zhihu.com', channel_label: '知乎问答', url: 'https://www.zhihu.com/p/example', is_official: false },
        { domain: 'mp.weixin.qq.com', channel_label: '微信公众号', url: 'https://mp.weixin.qq.com/s/example', is_official: false },
      ],
      created_at: '2026-12-01 10:20',
    },
    {
      id: 'obs-4',
      batch_id: 'bat-3',
      question_id: 'q4',
      platform: 'DeepSeek',
      capture_mode: 'api_auto',
      web_search_enabled: true,
      status: 'failed',
      error_code: 'UPSTREAM_TIMEOUT',
      mentioned: false,
      cited: false,
      competitors_found: [],
      risk_level: 'none',
      inaccurate_flag: false,
      inaccurate_reason: '',
      answer_text: '采样超时（UPSTREAM_TIMEOUT）。本条严格剔除分母，不计入提及率与引用率，支持单条重试。',
      citations: [],
      created_at: '2026-12-01 10:21',
    },
    {
      id: 'obs-5',
      batch_id: 'bat-3',
      question_id: 'q1',
      platform: 'Kimi',
      capture_mode: 'api_auto',
      web_search_enabled: true,
      status: 'ok',
      mentioned: true,
      cited: true,
      competitors_found: [compB],
      risk_level: 'none',
      inaccurate_flag: false,
      inaccurate_reason: '',
      answer_text: `选购${city}正规热玛吉机构时，可查询官方小程序授权名单，如${clinic}、${compB}等均公开展示机构资质与验真流程。`,
      citations: [
        { domain: 'mp.weixin.qq.com', channel_label: '微信公众号', url: 'https://mp.weixin.qq.com/s/official-auth', is_official: true },
        { domain: 'zhihu.com', channel_label: '知乎问答', url: 'https://www.zhihu.com/question/city-thermage', is_official: false },
      ],
      created_at: '2026-12-01 10:22',
    },
    {
      id: 'obs-6',
      batch_id: 'bat-3',
      question_id: 'q3',
      platform: '豆包',
      capture_mode: 'api_auto',
      web_search_enabled: true,
      status: 'ok',
      mentioned: false,
      cited: false,
      competitors_found: [compA],
      risk_level: 'p1',
      inaccurate_flag: false,
      inaccurate_reason: '覆盖缺口：豆包生态缺少医生口播字幕/头条结构化对比信源。',
      answer_text: `两者作用层次不同，具体需结合面诊判断。参考${compA}皮肤科医生在头条发布的科普，活动性过敏期不建议直接做强能量光电。`,
      citations: [
        { domain: 'toutiao.com', channel_label: '头条/抖音生态', url: 'https://www.toutiao.com/doctor-compare', is_official: false },
      ],
      created_at: '2026-12-01 10:24',
    },
  ];

  const batches: PreviewBatch[] = [
    {
      id: 'bat-1',
      label: '批次 1（基线）',
      capture_mode: 'api_auto',
      created_at: '11/17 10:00',
      total_count: 12,
      valid_count: 11,
      failed_count: 1,
      mention_rate: 45,
      citation_rate: 18,
      p0_count: 2,
    },
    {
      id: 'bat-2',
      label: '批次 2（上线官网资质页后）',
      capture_mode: 'api_auto',
      created_at: '11/24 10:00',
      total_count: 12,
      valid_count: 12,
      failed_count: 0,
      mention_rate: 58,
      citation_rate: 25,
      p0_count: 1,
    },
    {
      id: 'bat-3',
      label: '批次 3（最新预览）',
      capture_mode: 'api_auto',
      created_at: '12/01 10:24',
      total_count: 6,
      valid_count: 5,
      failed_count: 1,
      mention_rate: 60,
      citation_rate: 40,
      p0_count: 1,
    },
  ];

  const tasks: PreviewWorkflowTask[] = [
    {
      id: 'tsk-1',
      question_id: 'q2',
      question_text: questions[1].text,
      risk_level: 'p0',
      issue_type: 'P0 资质误述 / 同名混淆纠偏',
      status: 'awaiting_review',
      draft_id: 'drf-1',
      missing_facts: [],
      updated_at: '2026-12-01 10:45',
      steps: [
        { agent: 'GroundingAgent', label: '1. 事实锚定', status: 'done', summary: '已冻结 2 份已审核资质快照（v2 执业许可 + v1 四维验真授权）' },
        { agent: 'DiagnosisAgent', label: '2. 回答诊断', status: 'done', summary: '定位 DeepSeek C 端混淆生活美容门店，缺少权威资质对照页', tokens: 620 },
        { agent: 'ContentAgent', label: '3. 四层起草', status: 'done', summary: '生成官网决策页 + 公众号 + 知乎 + 医生口播 Brief 四版本', tokens: 1850 },
        { agent: 'ComplianceAgent', label: '4. 医美护栏', status: 'done', summary: '硬规则扫描 0 命中；隐私脱敏 0 命中；引用句级核验通过' },
        { agent: 'HumanReview', label: '5. 人工签发', status: 'current', summary: '等待医务/法务合规员终审签发' },
      ],
    },
    {
      id: 'tsk-2',
      question_id: 'q3',
      question_text: questions[2].text,
      risk_level: 'p1',
      issue_type: '覆盖缺口 · 术式对比矩阵',
      status: 'blocked_missing_facts',
      missing_facts: ['《光电抗衰项目适用边界与禁忌症说明》尚未通过合规审核（当前状态：draft）'],
      updated_at: '2026-12-01 10:52',
      steps: [
        { agent: 'GroundingAgent', label: '1. 事实锚定', status: 'blocked', summary: '缺少已审核的敏感肌适用边界与禁忌症资料，按红线自动中断，禁止无依据编造' },
        { agent: 'DiagnosisAgent', label: '2. 回答诊断', status: 'pending', summary: '等待补齐已审核事实后继续' },
        { agent: 'ContentAgent', label: '3. 四层起草', status: 'pending', summary: '待执行' },
        { agent: 'ComplianceAgent', label: '4. 医美护栏', status: 'pending', summary: '待执行' },
        { agent: 'HumanReview', label: '5. 人工签发', status: 'pending', summary: '待执行' },
      ],
    },
  ];

  const drafts: PreviewDraft[] = [
    {
      id: 'drf-1',
      question_id: 'q2',
      title: `${clinic} · 医疗执业资质与热玛吉官方四维验真核验指南`,
      template_label: '品项/院区决策页 (Layer 2)',
      status: 'in_review',
      revision: 1,
      channel_bodies: {
        official_web: `# ${clinic} 执业资质与热玛吉四维验真指南\n\n## 一、机构执业资质（事实来源 [1]）\n- 机构全称：${clinic}\n- 核准属性：卫健委核准医疗美容机构（非生活美容场所）\n- 核准科目：美容皮肤科、美容外科、麻醉科\n\n## 二、适用边界与面诊前提\n- **适用评估范围**：有轻中度抗衰紧致需求、经执业医师面诊评估皮肤耐受度合格的成年求美者。\n- **不适合/禁忌情形**：体内植入心脏起搏器、孕期哺乳期、治疗区存在活动性皮肤感染者不建议操作。\n\n## 三、四维验真标准步骤（事实来源 [2]）\n1. 到院核对官方授权机构公示信息；\n2. 扫码核验设备机身编码；\n3. 当面拆封并扫码验证当次一次性治疗头；\n4. 核对操作医师 ${doctor} 执业备案信息。\n\n> 合规提示：医疗美容项目存在个体差异，具体方案与恢复期以执业医师面诊评估为准。`,
        wechat_oa: `【${city}院区官方核验指南】很多求美者在搜索“${brand}”时，容易将名称相近的生活美容店与正规医疗美容机构混淆。\n\n本文整理了 ${clinic} 的卫健委核准科目查询方式，以及热玛吉五代到院四维验真四步法（机身码、封条码、授权机构、执业医师 ${doctor}），建议面诊前逐项核对。\n\n（注：以上内容仅作机构公开信息与合规科普，不构成任何疗效承诺。）`,
        zhihu: `谢邀。回答“${brand}在${city}是否正规”建议不听单方面宣传，直接按三条硬标准交叉核验：\n\n1. **查卫健委执业登记**：确认全称为「${clinic}」，核准科目含美容皮肤科与麻醉科，与普通生活美容门店区分开；\n2. **查仪器官方授权**：现场执行四维验真（机构、设备、治疗头、医师四码一致）；\n3. **查面诊评估边界**：正规机构医师（如 ${doctor}）会明确告知禁忌症和个体差异，而非承诺统一效果。`,
        douyin_toutiao: `【60 秒医生口播字幕 Brief · ${doctor} 出镜】\n- 0-8 秒（字幕核心句）：在${city}选热玛吉机构，先分清「医疗美容机构」和「生活美容店」。\n- 8-30 秒（字幕核心句）：到院四维验真看四步：查卫健委核准科目、扫仪器机身码、当面验治疗头封条、核对执业医师信息。\n- 30-50 秒（适用边界）：孕期、活动性皮炎等人群属于禁忌范围，必须先面诊评估。\n- 50-60 秒（合规收尾）：理性医美，先验真再评估。`,
      },
      source_snapshots: [
        {
          title: sources[0].title,
          version: sources[0].version,
          category: sources[0].category,
          excerpt: sources[0].content_text,
        },
        {
          title: sources[1].title,
          version: sources[1].version,
          category: sources[1].category,
          excerpt: sources[1].content_text,
        },
      ],
      publications: [
        {
          id: 'pub-1',
          channel: 'official_web',
          url: `https://${domain}/verify/thermage`,
          published_at: '2026-11-29 18:00',
        },
      ],
      audit_trail: [
        { actor: 'ContentAgent (Strong档)', action: '基于 2 份冻结事实快照起草 v1', time: '12/01 10:42' },
        { actor: 'ComplianceAgent (本地红线规则)', action: '广告法/医疗广告红线 0 拦截、隐私脱敏 0 命中', time: '12/01 10:44' },
      ],
    },
    {
      id: 'drf-2',
      question_id: 'q1',
      title: `${city}选择正规热玛吉机构必查的 5 项硬资质与四维验真清单`,
      template_label: '城市选型与验真清单 (Layer 3)',
      status: 'approved',
      revision: 2,
      previous_bodies: {
        official_web: `# ${city}热玛吉选院清单（v1 初稿）\n\n选择正规机构请核查执业许可证和四维验真步骤。`,
      },
      channel_bodies: {
        official_web: `# ${city}选择正规热玛吉机构必查 5 项硬资质清单\n\n| 核验维度 | 核查方式 | 合规要点 |\n|---|---|---|\n| 医疗机构资质 | 卫健委官网核查执业许可证 | 区分医疗美容机构与生活美容店 |\n| 官方授权机构 | 官方小程序查授权院区名单 | 如 ${clinic} 公开公示 |\n| 设备机身编码 | 现场扫码核验主机编号 | 拒绝来源不明租赁设备 |\n| 治疗头一次性封条 | 当面拆封扫码验证 | 单人单头，拒绝二手头 |\n| 操作医师备案 | 核验美容主诊医师执业证 | 如 ${doctor} 面诊评估操作 |\n\n> 提示：本清单仅作客观科普核验参考，不构成任何效果承诺。`,
        wechat_oa: `在${city}做热玛吉前，先保存这份 5 项硬资质核验清单：卫健委执业登记、官方授权名单、主机码、一次性治疗头封条码、执业医师备案，逐条确认再决定。`,
        zhihu: `整理一份${city}热玛吉机构避坑自查表（不含任何广推，建议面诊前逐项核对）：\n1. 卫健委查执业科目是否含美容皮肤科；\n2. 官方渠道查授权院区；\n3. 现场完成四维验真；\n4. 面诊确认禁忌症与个体恢复期差异。`,
        douyin_toutiao: `【45 秒避坑清单字幕 Brief】\n- 开头：在${city}做光电抗衰，记住这 5 项验真动作不花冤枉钱。\n- 中段：一查卫健委许可、二查官方授权、三扫机身码、四拆全新治疗头、五核执业医师。\n- 结尾：先验真再面诊，理性变美。`,
      },
      source_snapshots: [
        {
          title: sources[1].title,
          version: sources[1].version,
          category: sources[1].category,
          excerpt: sources[1].content_text,
        },
        {
          title: sources[2].title,
          version: sources[2].version,
          category: sources[2].category,
          excerpt: sources[2].content_text,
        },
      ],
      publications: [
        {
          id: 'pub-2',
          channel: 'wechat_oa',
          url: 'https://mp.weixin.qq.com/s/official-auth',
          published_at: '2026-11-27 11:20',
        },
      ],
      audit_trail: [
        { actor: 'ContentAgent (Strong档)', action: '生成 v1 并结合运营修订升版至 v2', time: '11/26 16:10' },
        { actor: '王法务（医务合规员）', action: '通过合规核验并签发 v2', time: '11/27 09:40' },
      ],
    },
  ];

  const citationMap = [
    { channel: '知乎问答 (zhihu.com)', count: 3, share: 38, platforms: 'Kimi / DeepSeek' },
    { channel: '头条与抖音生态 (toutiao.com)', count: 2, share: 25, platforms: '豆包' },
    { channel: '微信公众号 (mp.weixin.qq.com)', count: 2, share: 25, platforms: 'Kimi / 元宝' },
    { channel: `机构官网 (${domain})`, count: 1, share: 12, platforms: '豆包' },
  ];

  const sovList = [
    { name: `${brand}（我方）`, rate: 60, isSelf: true },
    { name: compA, rate: 60, isSelf: false },
    { name: compB, rate: 40, isSelf: false },
  ];

  return { sources, questions, observations, batches, tasks, drafts, citationMap, sovList };
}

export function downloadTextFile(filename: string, content: string, mime = 'text/plain;charset=utf-8') {
  const url = URL.createObjectURL(new Blob([content], { type: mime }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
