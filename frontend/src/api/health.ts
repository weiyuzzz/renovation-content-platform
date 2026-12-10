export async function checkApiHealth(): Promise<void> {
  const response = await fetch('/api/v1/health', {
    cache: 'no-store',
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(5000),
  })

  if (!response.ok) {
    throw new Error('Health request failed')
  }

  const health = await response.json()
  if (health?.status !== 'ok' || health?.service !== 'content-platform-api') {
    throw new Error('Unexpected health response')
  }
}
