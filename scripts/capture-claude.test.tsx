// 由 render_previews.py 複製到暫存的 mod 裡執行：以示範資料畫出狀態列，把節點樹印到 stdout
import { mock, test } from 'claude-code/testing'
import scenes from './scenes'

for (const [name, scene] of Object.entries(scenes as Record<string, any>)) {
  test(name, async ($, on) => {
    const now = Date.parse(scene.now)
    mock.env(on, { HOME: '/home/u' })
    on('fs.read', async (_, e) => {
      if (scene.layout && e.path === '/home/u/.claude/statusline.json') return { value: JSON.stringify(scene.layout) }
      throw new Error('ENOENT')
    })
    mock.clock(on, { now })
    mock.store(on)
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    on('session.measure', (_, e) => ({ changed: e.changed }))
    on('ui.status', () => ({ value: undefined }))
    on('session.model', () => ({ value: scene.model }))
    on('session.usage', () => ({
      value: {
        startedAt: 0,
        context: { window: 1_000_000, tokens: scene.tokens },
        rateLimits: [
          { kind: 'five_hour', percentUsed: scene.fiveHour, resetsAt: scene.fiveHourReset },
          { kind: 'seven_day', percentUsed: scene.sevenDay, resetsAt: scene.sevenDayReset },
        ],
        cost: { usd: scene.cost },
        promptCache: { isWarm: true, expiresAt: now + scene.cacheMinutes * 60_000 },
      },
    }))
    on('session.root', () => ({ value: '/home/u/my-project' }))
    on('settings.read', () => ({ value: { effortLevel: 'high' } }))
    on('process.run', (_, e) => {
      const stdout = JSON.stringify(e).includes('printf') ? '/home/u' : '## main\n M README.md\n'
      return { value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    })
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as never)
    const ui = await $.ui.mount({
      plugin: 'statusline',
      surface: 'terminal',
      component: 'StatusLine',
      props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: scene.columns },
    })
    await ui.drawn() // 第一次繪製會觸發讀取版面檔
    await ui.unmount()
    const again = await $.ui.mount({
      plugin: 'statusline',
      surface: 'terminal',
      component: 'StatusLine',
      props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: scene.columns },
    })
    console.log('@@' + name + '@@' + JSON.stringify(await again.drawn()))
    await again.unmount()
  })
}
