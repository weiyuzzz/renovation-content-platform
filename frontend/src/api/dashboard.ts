import type { Milestone } from './content'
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

export interface Dashboard {
  ips: { id: string; canonical_name: string }[]
  start: string
  end: string
  planned: number
  published: number
  playback: { milestone: Milestone; views: string | null; recorded: number }[]
  days: DayCounts[]
  items: DashboardItem[]
}

export const milestoneNames: Record<Milestone, string> = { 1: '首日', 3: '三日', 7: '七日' }
export const milestones: Milestone[] = [1, 3, 7]

export function readDashboard(start: string, end: string, ip: string, signal: AbortSignal) {
  const query = new URLSearchParams({ start, end })
  if (ip) query.set('ip_id', ip)
  return request<Dashboard>('/dashboard?' + query, { signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]) })
}
