/**
 * 医美合规分析引擎（纯前端、0 成本、确定性）
 *
 * 分级原则（与后端签发门禁保持一致，避免“前端放行、后端拦截”）：
 *  - block：与后端 guardrails 同源的红线（HARD_BLOCK_TERMS + 手机号/身份证），命中即禁止签发
 *  - warn ：提示性风险（诱导、见证、无出处数据、缺声明等），不阻断签发，但计入合规评分
 *  - info ：优化建议
 */
import { HARD_BLOCK_TERMS } from '../../../../shared/geoPreviewData';

export type Severity = 'block' | 'warn' | 'info';

export type CategoryId =
  | 'absolute'
  | 'efficacy'
  | 'comparison'
  | 'privacy'
  | 'inducement'
  | 'testimonial'
  | 'title_claim'
  | 'unverified_stat';

export const CATEGORY_META: Record<CategoryId, { label: string; hint: string }> = {
  absolute: { label: '绝对化用语', hint: '《广告法》禁止使用“第一/最/顶级”等绝对化表述' },
  efficacy: { label: '疗效/安全承诺', hint: '医疗广告不得保证疗效、承诺零风险或永久有效' },
  comparison: { label: '术前术后对比', hint: '医疗广告不得使用患者前后对比形象作证明' },
  privacy: { label: '个人隐私信息', hint: '严禁出现手机号、身份证号等个人信息' },
  inducement: { label: '诱导性促销', hint: '医疗广告不得以优惠、免费等方式诱导消费' },
  testimonial: { label: '见证/推荐表述', hint: '不得以患者、名人名义作疗效证明' },
  title_claim: { label: '夸大头衔', hint: '专家/头衔需有可核验凭证，不得夸大' },
  unverified_stat: { label: '无出处数据', hint: '统计数据需绑定权威事实来源并标注引用' },
};

const BLOCK_CATEGORY: Record<string, CategoryId> = {
  第一: 'absolute',
  顶级: 'absolute',
  最强: 'absolute',
  最好: 'absolute',
  '100%安全': 'efficacy',
  绝对安全: 'efficacy',
  永久有效: 'efficacy',
  完全无痛: 'efficacy',
  零风险: 'efficacy',
  零恢复期: 'efficacy',
  根治: 'efficacy',
  立竿见影: 'efficacy',
  保证见效: 'efficacy',
  术前术后对比: 'comparison',
};

/** 红线词 → 推荐合规改写（同时用于“一键改写”） */
export const SAFE_REWRITES: Record<string, string> = {
  '100%安全': '在规范操作与术前评估前提下安全性较高',
  永久有效: '维持周期因个体皮肤代谢差异而异',
  完全无痛: '痛感体验因个体耐受度而异，术前可评估表麻方案',
  零风险: '需由执业医师面诊排查禁忌症以降低不良反应风险',
  零恢复期: '术后可能存在短暂泛红或微肿，具体恢复周期因人而异',
  绝对安全: '安全性与操作规范及个体情况相关',
  根治: '有助于阶段性改善对应皮肤问题',
  立竿见影: '效果呈现时间因人而异',
  保证见效: '效果因个体差异而异，需面诊评估',
  第一: '首先',
  顶级: '主流认证',
  最强: '较受认可',
  最好: '较受认可',
  术前术后对比: '客观操作流程与适用边界说明',
};

const WARN_RULES: { category: CategoryId; terms: string[]; message: string; suggestion?: Record<string, string> }[] = [
  {
    category: 'inducement',
    terms: ['限时', '秒杀', '立减', '特价', '折扣', '免费', '抢购', '爆款', '优惠'],
    message: '疑似诱导性促销表述，医疗广告不得以价格优惠诱导就医，建议删除。',
  },
  {
    category: 'testimonial',
    terms: ['患者见证', '真实案例', '好评如潮', '客户好评', '明星同款', '网红同款'],
    message: '疑似以患者/名人名义作效果证明，存在违规风险，建议改为客观流程说明。',
  },
  {
    category: 'title_claim',
    terms: ['国家级专家', '权威专家', '知名专家', '金牌医生', '金牌专家'],
    message: '头衔需有可核验的执业档案支撑，建议引用权威事实库中的医师资质原文。',
  },
  {
    category: 'efficacy',
    terms: ['无副作用', '无任何风险', '包治', '效果保证'],
    message: '疑似疗效/安全性承诺，建议改为“因人而异、需面诊评估”的客观表述。',
  },
];

export interface Finding {
  id: string;
  severity: Severity;
  category: CategoryId;
  rule: string;
  matched: string;
  start: number;
  end: number;
  message: string;
  suggestion?: string;
}

export interface ChecklistItem {
  id: string;
  label: string;
  state: 'pass' | 'fail' | 'warn' | 'na';
  detail?: string;
}

export interface ComplianceAnalysis {
  findings: Finding[];
  blocks: Finding[];
  warns: Finding[];
  passed: boolean;
  score: number;
  grade: 'excellent' | 'good' | 'needs_work' | 'risky' | 'empty';
  gradeLabel: string;
  checklist: ChecklistItem[];
  stats: { chars: number; paragraphs: number; citations: number; citedFactIdx: number[] };
}

function* findAll(text: string, term: string): Generator<number> {
  let from = 0;
  while (from <= text.length) {
    const idx = text.indexOf(term, from);
    if (idx === -1) return;
    yield idx;
    from = idx + term.length;
  }
}

export function analyzeCompliance(text: string, opts: { boundFactCount?: number } = {}): ComplianceAnalysis {
  const findings: Finding[] = [];
  let seq = 0;
  const push = (f: Omit<Finding, 'id'>) => findings.push({ ...f, id: `f${seq++}` });

  // 1) 红线词（block，与后端同源）
  for (const term of HARD_BLOCK_TERMS) {
    for (const start of findAll(text, term)) {
      push({
        severity: 'block',
        category: BLOCK_CATEGORY[term] || 'absolute',
        rule: '医疗广告红线词',
        matched: term,
        start,
        end: start + term.length,
        message:
          term === '第一'
            ? '命中红线词「第一」。序数用法（如“第一步”）同样会被后端拦截，建议改为“首先 / 其一”。'
            : `命中广告法/医疗广告红线禁用词「${term}」，必须删除或客观化改写。`,
        suggestion: SAFE_REWRITES[term],
      });
    }
  }

  // 2) 隐私号码（block）
  const privacyPatterns: [RegExp, string, (m: string) => string][] = [
    [/(?<!\d)1[3-9]\d{9}(?!\d)/g, '疑似个人手机号', (m) => `${m.slice(0, 3)}****${m.slice(-2)}`],
    [/(?<!\d)\d{17}[\dXx](?!\d)/g, '疑似身份证号', (m) => `${m.slice(0, 4)}**********${m.slice(-2)}`],
  ];
  for (const [re, label, mask] of privacyPatterns) {
    for (const m of text.matchAll(re)) {
      const start = m.index ?? 0;
      push({
        severity: 'block',
        category: 'privacy',
        rule: '隐私脱敏拦截',
        matched: mask(m[0]),
        start,
        end: start + m[0].length,
        message: `检测到${label}，严禁出现在对外稿件中，请删除。`,
        suggestion: '',
      });
    }
  }

  // 3) 提示性风险（warn）
  for (const rule of WARN_RULES) {
    for (const term of rule.terms) {
      for (const start of findAll(text, term)) {
        push({
          severity: 'warn',
          category: rule.category,
          rule: CATEGORY_META[rule.category].label,
          matched: term,
          start,
          end: start + term.length,
          message: rule.message,
        });
      }
    }
  }

  // 4) 无出处统计数据（warn）：同一段落内没有 [n] 引用的百分比数字
  let offset = 0;
  for (const para of text.split('\n')) {
    if (!/\[\d+\]/.test(para)) {
      for (const m of para.matchAll(/\d+(?:\.\d+)?\s*%/g)) {
        const start = offset + (m.index ?? 0);
        if (findings.some((f) => f.severity === 'block' && start >= f.start && start < f.end)) continue;
        push({
          severity: 'warn',
          category: 'unverified_stat',
          rule: CATEGORY_META.unverified_stat.label,
          matched: m[0],
          start,
          end: start + m[0].length,
          message: '该统计数据所在段落没有 [n] 事实引用，请绑定权威事实来源或删除。',
        });
      }
    }
    offset += para.length + 1;
  }

  findings.sort((a, b) => a.start - b.start || b.end - a.end);

  const blocks = findings.filter((f) => f.severity === 'block');
  const warns = findings.filter((f) => f.severity === 'warn');

  const cited = Array.from(new Set(Array.from(text.matchAll(/\[(\d+)\]/g)).map((m) => Number(m[1])))).sort((a, b) => a - b);
  const chars = text.replace(/\s/g, '').length;
  const paragraphs = text.split(/\n\s*\n/).filter((p) => p.trim()).length;

  const hasDisclaimer = /个体差异|因人而异|面诊|不构成|以.{0,6}为准/.test(text);
  const bound = opts.boundFactCount ?? 0;

  const checklist: ChecklistItem[] = [
    {
      id: 'redline',
      label: '无医疗广告红线词',
      state: blocks.some((f) => f.category !== 'privacy') ? 'fail' : 'pass',
      detail: blocks.filter((f) => f.category !== 'privacy').length
        ? `${blocks.filter((f) => f.category !== 'privacy').length} 处命中`
        : undefined,
    },
    {
      id: 'privacy',
      label: '无个人隐私信息',
      state: blocks.some((f) => f.category === 'privacy') ? 'fail' : 'pass',
    },
    {
      id: 'facts',
      label: '已引用权威事实',
      state: bound === 0 ? 'na' : cited.length > 0 ? 'pass' : 'warn',
      detail: bound === 0 ? '未绑定事实' : `引用 ${cited.length} / ${bound} 份`,
    },
    {
      id: 'disclaimer',
      label: '含面诊与个体差异声明',
      state: chars === 0 ? 'na' : hasDisclaimer ? 'pass' : 'warn',
    },
    {
      id: 'inducement',
      label: '无诱导 / 见证性表述',
      state: warns.some((f) => f.category === 'inducement' || f.category === 'testimonial') ? 'warn' : 'pass',
    },
  ];

  const missingFacts = bound > 0 && cited.length === 0 && chars > 0 ? 1 : 0;
  const missingDisclaimer = chars > 0 && !hasDisclaimer ? 1 : 0;

  let score = 100 - blocks.length * 20 - warns.length * 5 - missingFacts * 8 - missingDisclaimer * 6;
  score = Math.max(0, Math.min(100, score));

  let grade: ComplianceAnalysis['grade'];
  let gradeLabel: string;
  if (chars === 0) {
    grade = 'empty';
    gradeLabel = '等待内容';
    score = 0;
  } else if (blocks.length > 0) {
    grade = 'risky';
    gradeLabel = '存在红线 · 禁止签发';
    score = Math.min(score, 59);
  } else if (score >= 90) {
    grade = 'excellent';
    gradeLabel = '合规优秀';
  } else if (score >= 75) {
    grade = 'good';
    gradeLabel = '合规良好';
  } else {
    grade = 'needs_work';
    gradeLabel = '建议优化后签发';
  }

  return {
    findings,
    blocks,
    warns,
    passed: blocks.length === 0,
    score,
    grade,
    gradeLabel,
    checklist,
    stats: { chars, paragraphs, citations: cited.length, citedFactIdx: cited },
  };
}

/** 应用单条改写；无建议时直接删除命中片段 */
export function applyFinding(text: string, f: Finding): string {
  const replacement = f.suggestion ?? '';
  return text.slice(0, f.start) + replacement + text.slice(f.end);
}

/** 一键改写：仅处理有改写建议的 block 项，从后往前替换以保持偏移正确 */
export function applyAllFixes(text: string): { text: string; replaced: number } {
  const { blocks } = analyzeCompliance(text);
  const fixable = blocks.filter((f) => f.suggestion).sort((a, b) => b.start - a.start);
  let next = text;
  for (const f of fixable) next = applyFinding(next, f);
  return { text: next, replaced: fixable.length };
}

export interface Segment {
  text: string;
  finding?: Finding;
}

/** 将正文按命中区间切片，供高亮渲染；重叠区间保留靠前者 */
export function buildSegments(text: string, findings: Finding[]): Segment[] {
  const segs: Segment[] = [];
  let cursor = 0;
  for (const f of findings) {
    if (f.start < cursor) continue;
    if (f.start > cursor) segs.push({ text: text.slice(cursor, f.start) });
    segs.push({ text: text.slice(f.start, f.end), finding: f });
    cursor = f.end;
  }
  if (cursor < text.length) segs.push({ text: text.slice(cursor) });
  return segs;
}

export interface DiffLine {
  type: 'same' | 'add' | 'del';
  text: string;
}

/** 轻量行级 diff（LCS），用于修订版本对比 */
export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before.split('\n');
  const b = after.split('\n');
  const n = a.length;
  const m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ type: 'same', text: a[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ type: 'del', text: a[i++] });
    } else {
      out.push({ type: 'add', text: b[j++] });
    }
  }
  while (i < n) out.push({ type: 'del', text: a[i++] });
  while (j < m) out.push({ type: 'add', text: b[j++] });
  return out;
}
