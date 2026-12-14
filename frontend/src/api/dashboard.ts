import type { Milestone, ScriptRow } from './content'
import { request } from './workspace'

export interface DayCounts {
  date: string
  planned: number
  published: number
}

export interface DashboardItem {
  plan_id: string
  ip_id: string
  ip_name: string
  title: string
  version_no: number
  status: 'scheduled' | 'published'
  scheduled_at: string
  published_at: string | null
  playback: Partial<Record<Milestone, { views: string | null }>>
}

export interface PlaybackTotal {
  milestone: Milestone
  views: string | null
  recorded: number
}

interface CapacityRow {
  ip_id: string
  ip_name: string
  planned: number
  published: number
  weekly_minimum: number | null
  status: 'evaluated' | 'incomplete' | 'paused'
  below_minimum: boolean | null
  below_attainment: boolean | null
}

export interface Dashboard {
  ips: { id: string; canonical_name: string }[]
  start: string
  end: string
  planned: number
  published: number
  playback: PlaybackTotal[]
  days: DayCounts[]
  items: DashboardItem[]
  pending_reviews: ScriptRow[]
  comparison: { ip_id: string; ip_name: string; planned: number; published: number; playback: PlaybackTotal[] }[]
  capacity: { start: string; end: string; complete: boolean; rows: CapacityRow[] }[]
  trial_metrics: TrialMetrics
}

export const milestoneNames: Record<Milestone, string> = { 1: '首日', 3: '三日', 7: '七日' }
export const milestones: Milestone[] = [1, 3, 7]

export function readDashboard(start: string, end: string, ip: string, signal: AbortSignal) {
  const query = new URLSearchParams({ start, end })
  if (ip) query.set('ip_id', ip)
  return request<Dashboard>('/dashboard?' + query, { signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]) })
}

export interface TrialCoverage {
  published: number
  recorded: number
  average: string | null
  sources: string[]
  plan_ids: string[]
}

interface BreakoutDecision {
  plan_id: string
  views: string | null
  baseline_samples: number
  baseline_median: string | null
  is_breakout: boolean | null
}

type ChangeStatus = 'comparable' | 'incomplete' | 'no_baseline' | 'zero_baseline' | 'increase' | 'decrease'

interface DailyChange {
  date: string
  current_plan_ids: string[]
  previous_plan_ids: string[]
  changes: {
    metric: 'published' | 'views'
    status: ChangeStatus
    change_pct: string | null
    previous: string | null
    current: string | null
  }[]
}

export interface TrialMetrics {
  alert_threshold_pct: number
  breakout_min_samples: number
  breakout_multiplier: number
  ips: (TrialCoverage & {
    ip_id: string
    ip_name: string
    accounts: (TrialCoverage & { account_id: string; handle: string })[]
    evaluated: number
    breakouts: number
    videos: BreakoutDecision[]
    daily: DailyChange[]
  })[]
  details: Record<string, { title: string; views: string | null }>
}
