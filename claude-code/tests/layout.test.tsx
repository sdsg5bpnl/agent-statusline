import { expect, mock, test } from 'claude-code/testing'
import { engine, measure, start, texts } from './engine'
import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

// 預設狀態的區塊：-- │ -- / -- │ cache -- │ cost -- │ ○ idle（42 格）與 5h -- │ 7d --（13 格）
async function draw($: Engine, columns: number) {
  const ui = await $.ui.mount({
    plugin: 'statusline',
    surface: 'terminal',
    component: 'StatusLine',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns },
  })
  const root = await ui.drawn()
  const red = await ui.find({ type: 'Text', text: /\?$|^statusline\.json/ })
  await ui.unmount()
  return { rows: 'children' in root ? (root.children ?? []).length : 0, red: red?.text }
}

// 假的家目錄與設定檔；file 為 undefined 表示沒有設定檔
function home(on: On, file?: string) {
  mock.env(on, { HOME: '/home/u' })
  on('fs.read', async (_, e) => {
    if (e.path === '/home/u/.claude/statusline.json' && file !== undefined) return { value: file }
    throw new Error('ENOENT')
  })
}

test('沒有設定檔：內容一行、額度靠右，下方留一行空白', async ($, on) => {
  home(on)
  expect((await draw($, 80)).rows).toBe(2)
})

test('變窄時以區塊為單位換行，空行仍在最後', async ($, on) => {
  home(on)
  // 34 格：左群分兩行，額度接在第二行右邊
  expect((await draw($, 35)).rows).toBe(3)
  expect((await draw($, 20)).rows).toBeGreaterThan(3)
})

test('設定檔：每個字串一列，空字串是空行', async ($, on) => {
  home(on, JSON.stringify({ lines: ['', '{model} {status} || {5h}', '{context} {cost} || {7d}', ''] }))
  expect((await draw($, 80)).rows).toBe(4)
})

test('拼錯的區塊名稱以紅色標出', async ($, on) => {
  home(on, JSON.stringify({ lines: ['{model} {modle}'] }))
  expect((await draw($, 80)).red?.endsWith('{modle}?')).toBe(true)
})

test('設定檔格式錯誤：顯示錯誤並用預設版面', async ($, on) => {
  home(on, '{ lines: ')
  const r = await draw($, 80)
  expect(r.red).toBe('statusline.json：不是合法的 JSON')
  expect(r.rows).toBe(3)
})

test('範本裡的文字照原樣顯示，並黏在後面的區塊前面', async ($, on) => {
  home(on, JSON.stringify({ lines: ['>w< || 用量 {5h} 喔'] }))
  const ui = await $.ui.mount({
    plugin: 'statusline',
    surface: 'terminal',
    component: 'StatusLine',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 80 },
  })
  expect((await ui.find({ type: 'Text', text: />w</ }))?.text).toBe('>w<')
  expect((await ui.find({ type: 'Text', text: /^用量/ }))?.text).toBe('用量 5h -- 喔')
  await ui.unmount()
})

// 狀態列上 cache 區塊的完整文字（外層 Text 含所有片段，非第一個區塊時前面帶著分隔線）
const cacheText = async ($: Engine) =>
  (await texts($)).map(t => t.replace(/^ │ /, '')).find(t => /^cache \S/.test(t))

test('還沒有回應時 cache 顯示 --', async ($, on) => {
  home(on)
  expect(await cacheText($)).toBe('cache --')
})

// 倒數靠每 5 秒的輪詢推進；假時鐘推進得越久輪詢越多，所以只推進幾分鐘
test('cache 倒數到分鐘，過期顯示 exp.', async ($, on) => {
  const clock = engine(on, { now: 1_000_000 })
  await start($) // session.start 啟動每 5 秒的輪詢
  await measure($, { cacheExpiresAt: 1_000_000 + 3 * 60_000 })
  expect(await cacheText($)).toBe('cache 3m')
  await clock.advance(60_000)
  expect(await cacheText($)).toBe('cache 2m')
  await clock.advance(90_000)
  expect(await cacheText($)).toBe('cache <1m')
  await clock.advance(60_000)
  expect(await cacheText($)).toBe('cache exp.')
})

test('cache.warnMinutes 設定錯誤時顯示錯誤，lines 照樣套用', async ($, on) => {
  home(on, JSON.stringify({ lines: ['{cache}'], cache: { warnMinutes: 'x' } }))
  const ui = await $.ui.mount({
    plugin: 'statusline',
    surface: 'terminal',
    component: 'StatusLine',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 120 },
  })
  expect((await ui.find({ type: 'Text', text: /^statusline\.json/ }))?.text).toBe(
    'statusline.json：cache.warnMinutes 必須是 0 以上的數字',
  )
  expect((await ui.find({ type: 'Text', text: /^cache / }))?.text).toBe('cache --')
  await ui.unmount()
})

test('cache 依模型分開：切到沒用過的模型顯示 --，切回來接著倒數', async ($, on) => {
  let model = 'claude-opus-5-5'
  const clock = engine(on, { now: 1_000_000, model: () => model })
  on('command.run', (_, e) => ({ value: e }))
  const switchTo = async (m: string) => {
    model = m
    await $.command.run({ command: 'model', args: '' } as never)
  }
  await start($)
  await measure($, { cacheExpiresAt: 1_000_000 + 30 * 60_000 })
  expect(await cacheText($)).toBe('cache 30m')

  await switchTo('claude-sonnet-5-5')
  expect(await cacheText($)).toBe('cache --')

  // Sonnet 的請求只更新 Sonnet 的倒數
  await clock.advance(60_000)
  await measure($, { cacheExpiresAt: 1_000_000 + 60_000 + 5 * 60_000 })
  expect(await cacheText($)).toBe('cache 5m')

  // 5 分鐘後切回 Opus：Opus 的 cache 還剩 25 分鐘
  await clock.advance(4 * 60_000)
  await switchTo('claude-opus-5-5')
  expect(await cacheText($)).toBe('cache 25m')

  // [1m] 後綴視為同一個模型
  await switchTo('claude-opus-5-5[1m]')
  expect(await cacheText($)).toBe('cache 25m')

  // 2 分鐘後再切回 Sonnet：它的 cache 已經過期
  await clock.advance(2 * 60_000)
  await switchTo('claude-sonnet-5-5')
  expect(await cacheText($)).toBe('cache exp.')
})

test('路徑、分支、模型用預設文字色，只有未提交標記與狀態上色', async ($, on) => {
  engine(on, { now: 1_000_000, git: '## main\n M a.md\n' })
  await start($)
  const ui = await $.ui.mount({
    plugin: 'statusline',
    surface: 'terminal',
    component: 'StatusLine',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 200 },
  })
  const tree = JSON.stringify(await ui.drawn())
  await ui.unmount()
  for (const text of ['/', ' (main', 'Opus 5.5']) {
    expect(tree).toContain(JSON.stringify({ type: 'Text', children: [text] }))
  }
  for (const [text, color] of [['*', 'yellow'], ['○ idle', 'green']]) {
    expect(tree).toContain(JSON.stringify({ type: 'Text', props: { color }, children: [text] }))
  }
})
