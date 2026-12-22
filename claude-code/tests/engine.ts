import { mock } from 'claude-code/testing'
import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

// 代替引擎回答 session.start 會讀的東西，並從 now 開始用假時鐘；
// cost 是 session 開始時已經累計的花費，store 是共用 plugin store 一開始的內容，git 是 git status 的輸出（沒給就當作不在 git repo）
export function engine(
  on: On,
  opts: { now: number; cost?: number; store?: Record<string, unknown>; file?: string; model?: () => string; git?: string },
) {
  mock.env(on, { HOME: '/home/u' })
  on('fs.read', async (_, e) => {
    if (e.path === '/home/u/.claude/statusline.json' && opts.file !== undefined) return { value: opts.file }
    throw new Error('ENOENT')
  })
  const clock = mock.clock(on, { now: opts.now })
  mock.store(on, opts.store)
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('ui.status', () => ({ value: undefined }))
  on('session.model', () => ({ value: opts.model?.() ?? 'claude-opus-5-5' }))
  on('session.usage', () => ({
    value: {
      startedAt: 0,
      context: { window: 1_000_000 },
      rateLimits: [],
      ...(opts.cost == null ? {} : { cost: { usd: opts.cost } }),
    },
  }))
  on('session.root', () => ({ value: '/' }))
  on('settings.read', () => ({ value: {} }))
  on('process.run', (_, e) => {
    const isGit = opts.git !== undefined && e.argv[0] === 'git'
    return {
      value: { exitCode: isGit ? 0 : 1, stdout: isGit ? opts.git! : '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
    }
  })
  return clock
}

export const start = ($: Engine) => $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as never)

export function measure($: Engine, m: { cost?: number; cacheExpiresAt?: number }) {
  return $.session.measure({
    context: { window: 1_000_000, tokens: 48_000 },
    rateLimits: [],
    ...(m.cost == null ? {} : { cost: { usd: m.cost } }),
    ...(m.cacheExpiresAt == null ? {} : { promptCache: { isWarm: true, expiresAt: m.cacheExpiresAt } }),
    changed: [...(m.cost == null ? [] : ['cost']), ...(m.cacheExpiresAt == null ? [] : ['promptCache'])],
  } as never)
}

// 狀態列上所有 Text 的文字，依繪製順序
export async function texts($: Engine): Promise<string[]> {
  const ui = await $.ui.mount({
    plugin: 'statusline',
    surface: 'terminal',
    component: 'StatusLine',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 200 },
  })
  const all = await ui.findAll({ type: 'Text' })
  await ui.unmount()
  return all.map(t => t.text)
}
