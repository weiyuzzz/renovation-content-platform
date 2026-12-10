export type DataSource = 'seed' | 'mock' | 'manual'
export const sourceNames: Record<DataSource, string> = { seed: '种子数据', mock: '模拟导入', manual: '人工导入' }

export interface IpOption {
  id: string
  canonical_name: string
  can_write: boolean
}

const formatter = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Shanghai',
})

export function chinaTime(iso: string) {
  return formatter.format(new Date(iso))
}

export function downloadJson(filename: string, value: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
