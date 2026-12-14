import { request, write, type Role } from './workspace'

export type ManagedRole = Role | 'advertiser' | 'lead_staff'

export const managedRoleNames: Record<ManagedRole, string> = {
  operator: '操盘手', owner: '老板', author: '编导', advertiser: '投放', lead_staff: '客资',
}

export interface AccessState {
  enabled: boolean
  roles: ManagedRole[]
  ip_ids: string[]
}

export interface ManagedUser extends AccessState {
  id: string
  username: string
  display_name: string
  revision: string
}

export interface UserDirectory {
  items: ManagedUser[]
  roles: { code: ManagedRole; name: string }[]
  ips: { id: string; canonical_name: string }[]
}

const path = '/settings/users'
export const userDirectory = {
  list: () => request<UserDirectory>(path),
  save: (body: AccessState & { display_name: string }, csrf: string, username: string, user?: ManagedUser) =>
    request<ManagedUser & { session_revoked: boolean }>(
      user ? path + '/' + encodeURIComponent(user.id) : path,
      user ? write('PUT', { ...body, expected_revision: user.revision }, csrf)
        : write('POST', { ...body, username }, csrf),
    ),
}
