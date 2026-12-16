export let aiPreviewEnabled = false
export let connectionsEnabled = false
export let growthEnabled = false
export let isMock = false
export let environmentName = ''
let base = ''

export async function loadRuntime() {
  const response = await fetch('/api/v1/runtime', { cache: 'no-store', signal: AbortSignal.timeout(10000) })
  if (!response.ok) throw new Error('Runtime unavailable')
  const runtime = await response.json()
  if (!['mock', 'account'].includes(runtime.mode)) throw new Error('Unknown workspace')
  growthEnabled = runtime.growth === true
  connectionsEnabled = growthEnabled && runtime.connections === true
  aiPreviewEnabled = connectionsEnabled && runtime.ai_preview === true
  isMock = runtime.mode === 'mock'
  base = isMock ? '/api/v1/mock/workspace' : '/api/v1/workspace'
  environmentName = isMock ? '测试环境' : runtime.environment === 'production' ? '正式环境'
    : runtime.environment === 'staging' ? '预发布环境' : '独立演练环境'
}

export type Role = 'operator' | 'owner' | 'author'
export type ProfileStatus = 'active' | 'incubating' | 'paused'

export interface Account {
  id: string
  username: string
  display_name: string
  role: Role
}

export interface Session {
  user: Omit<Account, 'role'> & { roles: Partial<Record<Role | "advertiser" | "lead_staff", string>> }
  csrf_token: string
}

export interface ProfileInput {
  canonical_name: string
  positioning: string
  voice: string
  audience: string
  avoid_topics: string[]
  must_topics: string[]
  owner_id: string | null
  status: ProfileStatus
  weekly_minimum: number | null
  douyin_handle: string | null
}

export interface Profile extends ProfileInput {
  id: string
  owner_name: string | null
  script_count: number
  published_count: number
}

export const statusNames: Record<ProfileStatus, string> = {
  active: '启用', incubating: '孵化中', paused: '暂停',
}
export const roleNames: Record<Role, string> = { operator: '操盘手', owner: '老板', author: '编导' }

export class ApiError extends Error {
  constructor(public status: number, message: string, public payload?: unknown) {
    super(message)
  }
}

async function send(path: string, options: RequestInit): Promise<Response> {
  const response = await fetch(base + path, {
    ...options,
    headers: { Accept: 'application/json', ...options.headers },
    signal: options.signal ?? AbortSignal.timeout(10000),
    cache: 'no-store',
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const message = typeof payload?.error?.message === 'string'
      ? payload.error.message
      : response.status === 404
        ? '未找到可访问的记录。'
        : '请求失败，请稍后重试。'
    throw new ApiError(response.status, message, payload)
  }
  return response
}

export async function download(path: string, options: RequestInit): Promise<Blob> {
  return (await send(path, options)).blob()
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await send(path, options)
  if (response.status === 204) return undefined as T
  return await response.json() as T
}

export function write(method: string, body?: object, csrf?: string): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  }
}

export const workspace = {
  accounts: (all = false) => request<{ items: Account[] }>('/accounts' + (all ? '?all_accounts=true' : '')),
  session: () => request<Session>('/auth/session'),
  signIn: (accountId: string) => request<Session>('/auth/login', write('POST', { account_id: accountId })),
  login: (username: string, password: string) => request<Session>('/auth/login', write('POST', { username, password })),
  signOut: (csrf: string) => request<void>('/auth/logout', write('POST', undefined, csrf)),
  profiles: () => request<{ items: Profile[]; editors: Omit<Account, 'role'>[] }>('/ips'),
  profile: (id: string, signal?: AbortSignal) => request<Profile>('/ips/' + encodeURIComponent(id), { signal }),
  save: (profile: ProfileInput, csrf: string, id?: string) =>
    request<Profile>(id ? '/ips/' + encodeURIComponent(id) : '/ips', write(id ? 'PUT' : 'POST', profile, csrf)),
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : '连接失败，请检查服务后重试。'
}
