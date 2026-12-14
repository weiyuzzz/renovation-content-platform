import type { MaterialReference } from './materials'
import { request, write } from './workspace'

export type State = 'draft' | 'pending_review' | 'changes_requested' | 'approved' | 'scheduled' | 'published'
export type Scope = 'general' | 'local_ads'
export type Channel = 'douyin' | 'xiaohongshu' | 'wechat_moments'
export type Risk = 'high' | 'medium' | 'low'
export type Command = 'submit' | 'approve' | 'return' | 'revise'
export interface IpOption {
  id: string
  canonical_name: string
  status: string
  positioning: string
  voice: string
  audience: string
  avoid_topics: string[]
  must_topics: string[]
  weekly_minimum: number | null
  can_write: boolean
}
export interface ScriptContent {
  content_provider: string | null
  construction_phase: string | null
  main_content: string | null
  opening: string | null
  middle: string | null
  ending: string | null
  compliance_checklist: string[]
  platform_copy: Record<Channel, string | null>
  cover_title_reference: string | null
  alternative_titles: Record<Channel, string[]>
  video_tag_references: string[]
}
export interface ScriptRow {
  id: string
  ip_id: string
  ip_name: string
  title: string
  status: State
  current_version_no: number | null
}
export interface Version {
  id: string
  version_no: number
  title: string
  content: ScriptContent
  submitted_at: string
  materials: MaterialReference[]
}
export interface Scan {
  id: string
  word_version: number
  draft_revision: number
  scope: Scope
  purpose: 'preview' | 'submission'
  outcome: 'blocked' | 'needs_reason' | 'clear'
  matches: { field: string; term: string; risk: Risk }[]
}
export interface Review {
  action: Command
  reason: string | null
  display_name: string
  version_no: number
  created_at: string
}
export interface Script extends Omit<ScriptRow, 'ip_name'> {
  topic_id: string | null
  draft_content: ScriptContent
  materials: MaterialReference[]
  revision: number
  check: Scan | null
  versions: Version[]
  reviews: Review[]
  plan: { id: string; scheduled_at: string; status: string } | null
}
export interface Candidate {
  version_id: string; title: string; version_no: number; ip_id: string; ip_name: string
}
export interface ScheduleItem {
  id: string; ip_id: string; script_id: string; title: string; version_no: number
  revision: number; scheduled_at: string; status: 'scheduled' | 'published'
}
export interface Calendar {
  ips: IpOption[]; items: ScheduleItem[]; candidates: Candidate[]
}

export type Milestone = 1 | 3 | 7
export interface PlaybackValues {
  views: string | null
  likes: string | null
  comments: string | null
  completion_rate: string | null
  observed_at: string
}
export interface Publication {
  plan: Omit<ScheduleItem, 'revision'> & { ip_name: string }
  accounts: { id: string; handle: string }[]
  video: { id: string; ad_request_id: string | null; published_at: string; url: string; external_video_id: string | null; source: string; handle: string } | null
  metrics: { milestone: Milestone; snapshot: (PlaybackValues & { source: string }) | null }[]
}

export const states: Record<State, string> = {
  draft: '草稿', pending_review: '待审核', changes_requested: '已退回', approved: '已定稿',
  scheduled: '已排期', published: '已发布',
}
export const risks: Record<Risk, string> = { high: '高风险', medium: '中风险', low: '低风险' }
export const channels: Record<Channel, string> = { douyin: '抖音', xiaohongshu: '小红书', wechat_moments: '朋友圈' }
export const fields: Record<keyof ScriptContent, string> = {
  content_provider: '内容提供方', construction_phase: '施工阶段', main_content: '主体内容',
  opening: '内容开头', middle: '中段内容', ending: '内容结尾', compliance_checklist: '违禁词核查表',
  platform_copy: '多平台发布文案', cover_title_reference: '封面标题参考',
  alternative_titles: '分平台备选标题', video_tag_references: '视频标签参考',
}
export const contentApi = {
  list: (filters: Record<string, string> = {}) => request<{ ips: IpOption[]; items: ScriptRow[] }>('/scripts?' + new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ''))),
  detail: (id: string) => request<Script>('/scripts/' + encodeURIComponent(id)),
  save: (body: object, csrf: string, id?: string) => request<Script>(
    id ? '/scripts/' + encodeURIComponent(id) : '/scripts', write(id ? 'PUT' : 'POST', body, csrf)),
  check: (id: string, expected_revision: number, scope: Scope, csrf: string) =>
    request<Scan>('/scripts/' + encodeURIComponent(id) + '/compliance', write('POST', { expected_revision, scope }, csrf)),
  act: (id: string, body: object, csrf: string) =>
    request<Script>('/scripts/' + encodeURIComponent(id) + '/transitions', write('POST', body, csrf)),
  words: (scope: Scope) => request<{ word_version: number; items: { term: string; risk: Risk; platform_scope: Scope }[] }>(
    '/compliance/words?' + new URLSearchParams({ scope })),
  publication: (id: string) => request<Publication>('/schedule/' + encodeURIComponent(id) + '/publication'),
  registerPublication: (id: string, body: object, csrf: string) =>
    request('/schedule/' + encodeURIComponent(id) + '/publication', write('POST', body, csrf)),
  savePlayback: (id: string, milestone: Milestone, body: PlaybackValues, csrf: string) =>
    request('/published-videos/' + encodeURIComponent(id) + '/metrics/' + milestone, write('PUT', body, csrf)),
  calendar: (start: string, end: string) => request<Calendar>('/schedule?' + new URLSearchParams({ start, end })),
  place: (version_id: string, scheduled_at: string, csrf: string) =>
    request('/schedule', write('POST', { version_id, scheduled_at }, csrf)),
  move: (item: ScheduleItem, scheduled_at: string, csrf: string) =>
    request('/schedule/' + item.id, write('PATCH', { scheduled_at, expected_revision: item.revision }, csrf)),
}
export function localTime(value: string) {
  const date = new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z')
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(date)
}
