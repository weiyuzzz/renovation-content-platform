// Remove credentials from the current history entry before mounting the workspace.
const match = /^\/connections\/callback\/(douyin|feishu)$/.exec(location.pathname)
let pending: { provider: 'douyin' | 'feishu'; state: string; code: string } | undefined
if (match) {
  const query = new URLSearchParams(location.search)
  history.replaceState(null, '', '/connections')
  pending = {
    provider: match[1] === 'feishu' ? 'feishu' : 'douyin',
    state: query.get('state') ?? '',
    code: query.has('error') ? '' : query.get('code') ?? '',
  }
}
export function takeCallback() {
  const result = pending
  pending = undefined
  return result
}
