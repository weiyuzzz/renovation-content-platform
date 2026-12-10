import { request, write } from './workspace'

export type MaterialKind = 'video' | 'image' | 'cover'
export interface Asset {
  id: string
  ip_id: string
  kind: MaterialKind
  filename: string
  mime: string
  bytes: number | null
  state: string
  file_url: string | null
  thumbnail_url: string | null
}
export interface Material extends Asset {
  tags: string[]
  references: number
}
export interface MaterialReference extends Asset {
  material_id: string
  usage_position: string | null
}
export interface MaterialPage {
  ips: { id: string; canonical_name: string }[]
  items: Material[]
  total: number
}
export const materialKinds: Record<MaterialKind, string> = { video: '视频', image: '图片', cover: '封面' }
export const assetTags = (value: string) => [...new Set(value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean))]

export function listMaterials(filter: { ip?: string; kind?: MaterialKind | ''; q?: string; tags?: string[]; page?: number; ready?: boolean }) {
  const query = new URLSearchParams()
  if (filter.ip) query.set('ip_id', filter.ip)
  if (filter.kind) query.set('kind', filter.kind)
  if (filter.q) query.set('q', filter.q)
  if (filter.page) query.set('page', String(filter.page))
  if (filter.ready) query.set('ready', 'true')
  for (const tag of filter.tags ?? []) query.append('tags', tag)
  return request<MaterialPage>('/materials?' + query, { signal: AbortSignal.timeout(10000) })
}

const supportedTypes: Record<string, string> = {
  mp4: 'video/mp4', jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp',
}
export const fileType = (file: File) => supportedTypes[file.name.split('.').at(-1)?.toLowerCase() ?? '']

export function uploadMaterial(file: File, entry: { ip_id: string; kind: MaterialKind; tags: string[] }, csrf: string) {
  return request<{ id: string }>('/materials', {
    method: 'POST',
    headers: {
      'Content-Type': fileType(file) ?? 'application/octet-stream',
      'X-Material-Metadata': encodeURIComponent(JSON.stringify({ ...entry, filename: file.name })),
      'X-CSRF-Token': csrf,
    },
    signal: AbortSignal.timeout(30 * 60 * 1000),
    body: file,
  })
}

export function saveMaterialTags(id: string, tags: string[], csrf: string) {
  return request<{ tags: string[] }>('/materials/' + encodeURIComponent(id) + '/tags', write('PUT', { tags }, csrf))
}
