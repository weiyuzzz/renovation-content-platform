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
  archived: boolean
  provider: string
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
  multipart: boolean
}
export const materialKinds: Record<MaterialKind, string> = { video: '视频', image: '图片', cover: '封面' }
export const assetTags = (value: string) => [...new Set(value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean))]

export function listMaterials(filter: { ip?: string; kind?: MaterialKind | ''; q?: string; tags?: string[]; page?: number; ready?: boolean; archived?: boolean }) {
  const query = new URLSearchParams()
  if (filter.ip) query.set('ip_id', filter.ip)
  if (filter.kind) query.set('kind', filter.kind)
  if (filter.q) query.set('q', filter.q)
  if (filter.page) query.set('page', String(filter.page))
  if (filter.archived) query.set('archived', 'true')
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


const PART_BYTES = 8 * 1024 ** 2
type UploadProgress = { phase: 'checking' | 'uploading' | 'processing'; completed: number; size: number }

export async function multipartMaterial(
  file: File, entry: { ip_id: string; kind: MaterialKind; tags: string[] }, csrf: string,
  signal: AbortSignal, notify: (progress: UploadProgress) => void,
) {
  const hashes: string[] = []
  for (let offset = 0; offset < file.size; offset += PART_BYTES) {
    signal.throwIfAborted()
    const chunk = await file.slice(offset, offset + PART_BYTES).arrayBuffer()
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', chunk))
    hashes.push(Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join(''))
    notify({ phase: 'checking', completed: offset + chunk.byteLength, size: file.size })
  }
  signal.throwIfAborted()
  const session = await request<{ id: string; part_size: number; received: number[]; status: string }>('/material-uploads', {
    ...write('POST', { ...entry, filename: file.name, mime: fileType(file), size: file.size, hashes }, csrf),
    signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
  })
  let completed = session.received.reduce((total, part) => total + Math.min(PART_BYTES, file.size - (part - 1) * PART_BYTES), 0)
  notify({ phase: 'uploading', completed, size: file.size })
  if (session.status === 'ready') return { id: session.id }
  if (session.part_size !== PART_BYTES) throw new Error('Upload chunk size differs.')
  const received = new Set(session.received)
  const route = '/material-uploads/' + encodeURIComponent(session.id)
  for (let index = 0; index < hashes.length; index++) {
    signal.throwIfAborted()
    if (received.has(index + 1)) continue
    const chunk = file.slice(index * PART_BYTES, (index + 1) * PART_BYTES)
    await request(route + '/parts/' + (index + 1), {
      method: 'PUT', headers: { 'Content-Type': 'application/octet-stream', 'X-CSRF-Token': csrf },
      body: chunk, signal: AbortSignal.any([signal, AbortSignal.timeout(120000)]),
    })
    completed += chunk.size
    notify({ phase: 'uploading', completed, size: file.size })
  }
  notify({ phase: 'processing', completed, size: file.size })
  return request<{ id: string }>(route + '/complete', {
    ...write('POST', undefined, csrf), signal: AbortSignal.any([signal, AbortSignal.timeout(600000)]),
  })
}

export interface MaterialUsage {
  script_id: string
  title: string
  usage_position: string | null
  version_no: number | null
}

export const getMaterialReferences = (id: string) =>
  request<{ items: MaterialUsage[] }>('/materials/' + encodeURIComponent(id) + '/references')

export const batchMaterialTags = (material_ids: string[], tags: string[], csrf: string) =>
  request<{ updated: number }>('/materials/tags/batch', write('PUT', { material_ids, tags }, csrf))

export const archiveMaterial = (id: string, archived: boolean, csrf: string) =>
  request('/materials/' + encodeURIComponent(id) + '/archive', write('PUT', { archived }, csrf))
