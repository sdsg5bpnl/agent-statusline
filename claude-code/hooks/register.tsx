import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, SessionRateLimit, Timer } from 'claude-code'

import type { LayoutFile, Limit, Repo, Snapshot } from '../types'

const snap = atom({ plugin: 'statusline', key: 'snap' } as const, {
  model: null,
  effort: null,
  tokens: null,
  window: null,
  limits: [],
  repo: null,
  isWorking: false,
  costUsd: null,
  cacheExpiresAt: null,
  cacheByModel: {},
  now: null,
} as Snapshot)

// 家目錄只查一次；查不到就回空字串，路徑照原樣顯示
let homeDir: Promise<string> | undefined
function readHome($: EngineInterface): Promise<string> {
  homeDir ??= $.process
    .run(['sh', '-c', 'printf %s "$HOME"'], { timeoutMs: 5000 })
    .then(r => (r.exitCode === 0 ? r.stdout.replace(/\/+$/, '') : ''))
    .catch(() => '')
  return homeDir
}

// 專案名稱取 session 根目錄，在家目錄底下時以 ~ 開頭；branch 與是否有未提交修改來自 git status
async function readRepo($: EngineInterface): Promise<Repo> {
  const root = await $.session.root()
  const home = await readHome($)
  const project =
    home && (root === home || root.startsWith(home + '/')) ? '~' + root.slice(home.length) : root
  try {
    // --no-optional-locks：背景輪詢不搶 index.lock，避免干擾使用者自己下的 git 指令
    const r = await $.process.run(['git', '--no-optional-locks', 'status', '--porcelain=v1', '--branch'], {
      cwd: root,
      timeoutMs: 5000,
    })
    if (r.exitCode !== 0) return { project, branch: null, isDirty: false }
    const [head = '', ...rest] = r.stdout.split('\n')
    const m = /^## (?:No commits yet on )?(.+?)(?:\.\.\.|$| \[)/.exec(head)
    const branch = m?.[1] ? m[1].replace(/^HEAD \(no branch\)$/, 'HEAD') : null
    return { project, branch, isDirty: rest.some(l => l.trim() !== '') }
  } catch {
    return { project, branch: null, isDirty: false }
  }
}

const sameRepo = (a: Repo | null, b: Repo) =>
  a !== null && a.project === b.project && a.branch === b.branch && a.isDirty === b.isDirty

// 沒變就不寫 state，避免每次輪詢都重畫
async function refreshRepo($: EngineInterface) {
  const repo = await readRepo($)
  const { repo: current } = await read($, snap)
  if (!sameRepo(current ?? null, repo)) await update($, snap, s => ({ ...s, repo }))
}

// 額度是帳號層級的，但每個 session 只知道自己最後一次 API 回應帶回的數字。
// 把最新一筆讀數連同時間寫進各 session 共用的 $.store，輪詢時取回，讓所有 session 顯示同一份
const LIMITS_KEY = 'limits'
type SharedLimits = { limits: Limit[]; at: number }

function isSharedLimits(v: unknown): v is SharedLimits {
  const o = v as SharedLimits | undefined
  return typeof o?.at === 'number' && Array.isArray(o.limits)
}

// 重置時間已過的窗口，舊讀數不再成立，拿掉後狀態列顯示 --，等下一次回應帶回新數字
const live = (limits: readonly Limit[], now: number) =>
  limits.filter(l => !l.resetsAt || !(Date.parse(l.resetsAt) <= now))

const sameLimits = (a: readonly Limit[] | undefined, b: readonly Limit[]) =>
  JSON.stringify(a ?? []) === JSON.stringify(b)

// 只在比共用的那筆新時才寫；寫入衝突（別的 session 剛寫）就放棄，下一次讀數再寫
async function publishLimits($: EngineInterface, limits: readonly Limit[]) {
  if (!limits.length) return
  try {
    const now = await $.clock.now()
    const held = await $.store.get(LIMITS_KEY, { isVersioned: true })
    if (isSharedLimits(held.value) && held.value.at >= now) return
    const value: SharedLimits = { limits: limits.map(l => ({ ...l })), at: now }
    await $.store.set(LIMITS_KEY, value, { ifVersion: held.version })
  } catch {
    // store 拿不到鎖時略過
  }
}

// 取共用的最新讀數（沒有就用自己的），去掉已過重置時間的窗口，有變才寫 state
async function pullLimits($: EngineInterface) {
  const [shared, now, current] = await Promise.all([
    $.store.get(LIMITS_KEY).catch(() => undefined),
    $.clock.now(),
    read($, snap),
  ])
  const source = isSharedLimits(shared) ? shared.limits : (current.limits ?? [])
  const limits = live(source, now)
  if (!sameLimits(current.limits, limits)) await update($, snap, s => ({ ...s, limits }))
}

const money = (usd: number) => `$${usd.toFixed(2)}`

const POLL_MS = 5000
let poller: Timer | undefined
let isPolling = false

const WINDOWS: [kind: string, label: string][] = [
  ['five_hour', '5h'],
  ['seven_day', '7d'],
]

const pad = (n: number) => String(n).padStart(2, '0')

// claude-opus-5-5[1m] → Opus 5.5
function modelName(id: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d+))?/.exec(id.replace(/\[.*\]$/, ''))
  const [, name, major, minor] = m ?? []
  if (!name || !major) return id
  const family = name.charAt(0).toUpperCase() + name.slice(1)
  return minor ? `${family} ${major}.${minor}` : `${family} ${major}`
}

function tokens(n: number): string {
  if (n >= 1_000_000) return `${+(n / 1_000_000).toFixed(1)}M`
  if (n >= 1000) return `${Math.round(n / 1000)}k`
  return String(n)
}

function resetText(kind: string, resetsAt: string | undefined): string {
  if (!resetsAt) return ''
  const t = new Date(resetsAt)
  if (Number.isNaN(t.getTime())) return ''
  const hm = `${pad(t.getHours())}:${pad(t.getMinutes())}`
  return kind === 'five_hour' ? hm : `${pad(t.getMonth() + 1)}/${pad(t.getDate())} ${hm}`
}

const levelColor = (pct: number) => (pct >= 80 ? 'red' : pct >= 50 ? 'yellow' : 'green')

// prompt cache 剩下的毫秒數；還沒有回應（沒有到期時間）時是 null
const cacheLeft = (expiresAt: number | null | undefined, now: number | null | undefined) =>
  expiresAt == null || now == null ? null : expiresAt - now

// 倒數只顯示到分鐘：顯示的文字會變時才寫 state，避免每次輪詢都重畫
const cacheBucket = (left: number | null) =>
  left == null ? 'none' : left <= 0 ? 'exp' : left < 60_000 ? 'lt1' : String(Math.floor(left / 60_000))

// prompt cache 依模型分開：切到別的模型時顯示那個模型自己的到期時間，沒用過就是 --；
// 切回原本的模型時，它的 cache 若還沒過期就接著倒數。[1m] 等後綴不另外算，免得兩種寫法來回切換
const cacheKey = (model: string | null) => (model ?? '').replace(/\[.*\]$/, '')

function withModel(s: Snapshot, model: string, now: number): Snapshot {
  if (cacheKey(model) === cacheKey(s.model)) return { ...s, model }
  return { ...s, model, cacheExpiresAt: s.cacheByModel?.[cacheKey(model)] ?? null, now }
}

async function tickCache($: EngineInterface) {
  const [now, s] = await Promise.all([$.clock.now(), read($, snap)])
  if (cacheBucket(cacheLeft(s.cacheExpiresAt, now)) === cacheBucket(cacheLeft(s.cacheExpiresAt, s.now))) return
  await update($, snap, c => ({ ...c, now }))
}

const LEVELS = ['low', 'medium', 'high', 'xhigh', 'max']

// 從合併後的 settings 找目前模型的 effort：先看 modelSettings.<model>.effortLevel，再看 effortLevel
function effortFrom(settings: Readonly<Record<string, unknown>>, model: string): string | null {
  const per = settings.modelSettings as Record<string, { effortLevel?: unknown }> | undefined
  const level = per?.[model]?.effortLevel ?? settings.effortLevel
  return typeof level === 'string' && LEVELS.includes(level) ? level : null
}

// /model、/effort、設定檔變更後重讀模型與 effort；讀不到 effort 時保留原值，等下一次回應校正
async function refreshModel($: EngineInterface, settings: Readonly<Record<string, unknown>>) {
  const [model, usage, current] = await Promise.all([$.session.model(), $.session.usage(), read($, snap)])
  // context 上限跟著模型走，切換後一併更新
  const next = {
    model,
    effort: effortFrom(settings, model) ?? current.effort,
    window: usage.context.window || current.window,
  }
  // 沒變就不寫 state，避免輪詢時每次都重畫
  if (next.model === current.model && next.effort === current.effort && next.window === current.window) return
  // 換了模型才需要現在時間，重算那個模型的 cache 倒數
  const now = cacheKey(model) === cacheKey(current.model) ? 0 : await $.clock.now()
  await update($, snap, s => ({ ...withModel(s, next.model, now), effort: next.effort, window: next.window }))
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    $.ui.status(undefined) // 清掉舊版留下的單行狀態
    const [model, usage, now] = await Promise.all([$.session.model(), $.session.usage(), $.clock.now()])
    const expiresAt = usage.promptCache?.expiresAt ?? null
    await update($, snap, s => ({
      ...s,
      model,
      tokens: usage.context.tokens ?? null,
      window: usage.context.window,
      limits: usage.rateLimits,
      costUsd: usage.cost?.usd ?? null,
      cacheExpiresAt: expiresAt,
      cacheByModel: expiresAt == null ? {} : { [cacheKey(model)]: expiresAt },
      now,
      isWorking: false,
    }))
    // 這裡的 rateLimits 可能是很久以前的讀數（例如 mod 重新載入時），只讀共用的那份、不寫回
    await Promise.all([refreshRepo($), pullLimits($)])
    await refreshModel($, await $.settings.read())

    // 終端機外切 branch、commit，在互動式選單改模型、effort，或其他 session 拿到新的額度讀數，都要跟上：定時重讀，上一輪沒跑完就跳過
    poller?.cancel()
    poller = $.clock.every(POLL_MS, async () => {
      if (isPolling) return
      isPolling = true
      try {
        await Promise.all([
          refreshRepo($),
          pullLimits($),
          refreshLayout($),
          $.settings.read().then(s => refreshModel($, s)),
          tickCache($),
        ])
      } finally {
        isPolling = false
      }
    })
    return r
  })

  // 切換模型或 effort 的指令跑完後立即刷新
  for (const command of ['model', 'effort', 'fast']) {
    on('command.run', { command }, async ($, e, next) => {
      const r = await next(e)
      const level = e.args.trim().toLowerCase()
      await refreshModel($, await $.settings.read())
      if (e.command === 'effort' && LEVELS.includes(level)) {
        await update($, snap, s => ({ ...s, effort: level }))
      }
      return r
    })
  }

  // 主對話回合開始 → thinking；結束（含中斷）→ idle。寫進 state 會讓狀態列重畫
  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) await update($, snap, s => ({ ...s, isWorking: true }))
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const r = await next(e)
    if (e.agentId === undefined) {
      await update($, snap, s => ({ ...s, isWorking: false }))
      await refreshRepo($)
    }
    return r
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId === undefined) {
      const effort = e.effort === undefined ? null : String(e.effort)
      const now = await $.clock.now()
      await update($, snap, s => ({ ...withModel(s, e.model, now), effort }))
    }
    return yield* next(e)
  })

  on('session.measure', async ($, e, next) => {
    // 每次請求都會推遲 cache 到期時間；同時記下現在時間，倒數從這一刻重新算。
    // 到期時間記在發出請求的模型底下；只在它變了時才讀，免得切換模型後又被舊模型的時間蓋回去
    const expiresAt = e.changed.includes('promptCache') ? (e.promptCache?.expiresAt ?? null) : null
    const now = expiresAt == null ? null : await $.clock.now()
    await update($, snap, s => ({
      ...s,
      ...(expiresAt == null
        ? {}
        : { cacheExpiresAt: expiresAt, cacheByModel: { ...s.cacheByModel, [cacheKey(s.model)]: expiresAt } }),
      tokens: e.context.tokens ?? s.tokens,
      window: e.context.window,
      limits: e.rateLimits.length ? e.rateLimits : s.limits,
      costUsd: e.cost?.usd ?? s.costUsd,
      now: now ?? s.now,
    }))
    if (e.changed.includes('rateLimits')) await publishLimits($, e.rateLimits)
    return next(e)
  })

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    // 舊版存下的 state 可能缺欄位，一律用 == null 判斷
    const [s, file] = await Promise.all([read($, snap), read($, layoutFile)])
    // 第一次畫時還沒讀過設定檔，先讀一次；之後跟著輪詢更新
    if (!file.isRead) void refreshLayout($)
    const parsed = parseLayoutFile(file.text)
    const { Box, Text } = $.ui.resolve(e)
    const cols = Math.max(1, e.props.columns - 1)

    // 依設定逐列排版；內容列放不下時以區塊為單位換行，空字串的列是一行空白
    const templates = parsed.lines ?? DEFAULT_LINES
    const lines = [
      ...(parsed.error ? [{ left: [errorBlock(parsed.error)], right: [] }] : []),
      ...templates.flatMap((t): (Row | 'blank')[] => {
        const r = parseLine(t)
        return r === 'blank'
          ? ['blank']
          : layout(blocks(r.left, s, parsed.options), blocks(r.right, s, parsed.options), cols)
      }),
    ]

    const seg = (g: Seg, i: number) => (
      <Text key={String(i)} dimColor={g.dim} color={g.color} bold={g.bold}>
        {g.text}
      </Text>
    )
    const line = (blocks: Block[]) =>
      blocks.map((b, i) => (
        <Text key={b.key} wrap="truncate-end">
          {i > 0 ? <Text dimColor>{SEP}</Text> : null}
          {b.segs.map(seg)}
        </Text>
      ))

    const drawn = lines.slice(0, Math.max(1, e.props.maxRows)).map((r, i) =>
      r === 'blank' ? (
        <Text key={String(i)}> </Text>
      ) : (
        <Box key={String(i)} flexDirection="row" justifyContent="space-between" width="100%">
          <Box flexDirection="row" flexShrink={1}>{line(r.left)}</Box>
          <Box flexDirection="row" flexShrink={0}>{line(r.right)}</Box>
        </Box>
      ),
    )
    return <Box flexDirection="column" width="100%">{drawn}</Box>
  })
}

// 版面設定檔：~/.claude/statusline.json 的 lines，一個元素是一列。
// {名稱} 是區塊，|| 左邊靠左、右邊靠右，空字串是一行空白；其他文字照原樣顯示
const DEFAULT_LINES = ['{repo} {model} {context} {cache} {cost} {status} || {5h} {7d}', '']

// 版面以外的選項；沒寫的欄位用預設值
type Options = { cacheWarnMinutes: number }
const DEFAULT_OPTIONS: Options = { cacheWarnMinutes: 5 }
const LAYOUT_PATH = '/.claude/statusline.json'

const layoutFile = atom({ plugin: 'statusline', key: 'layout' } as const, {
  text: null,
  isRead: false,
} as LayoutFile)

// 讀設定檔原文存進 state；內容沒變就不寫，避免每次輪詢都重畫
async function refreshLayout($: EngineInterface) {
  const home = await $.env.get('HOME')
  const text = home ? await $.fs.read(home + LAYOUT_PATH).catch(() => null) : null
  const current = await read($, layoutFile)
  if (current.isRead && current.text === text) return
  await update($, layoutFile, () => ({ text, isRead: true }))
}

type ParsedLayout = { lines: string[] | null; options: Options; error: string | null }

// 沒有檔案時用預設版面；格式錯誤時也用預設值，並在最上面顯示錯誤。
// lines 與 cache 各自檢查：一邊寫錯不影響另一邊
function parseLayoutFile(text: string | null): ParsedLayout {
  if (text == null) return { lines: null, options: DEFAULT_OPTIONS, error: null }
  let file: { lines?: unknown; cache?: { warnMinutes?: unknown } } | null
  try {
    file = JSON.parse(text)
  } catch {
    return { lines: null, options: DEFAULT_OPTIONS, error: 'statusline.json：不是合法的 JSON' }
  }
  const errors: string[] = []
  let lines: string[] | null = null
  if (file?.lines !== undefined) {
    if (Array.isArray(file.lines) && file.lines.every(l => typeof l === 'string')) lines = file.lines
    else errors.push('lines 必須是字串陣列')
  }
  const options = { ...DEFAULT_OPTIONS }
  const warn = file?.cache?.warnMinutes
  if (warn !== undefined) {
    if (typeof warn === 'number' && warn >= 0) options.cacheWarnMinutes = warn
    else errors.push('cache.warnMinutes 必須是 0 以上的數字')
  }
  return { lines, options, error: errors.length ? `statusline.json：${errors.join('；')}` : null }
}

// 範本裡的一個區塊：name 為 null 時是單純的文字。
// 文字黏在後面那個區塊的前面（最後一段文字黏在最後一個區塊後面），換行時一起移動
type Item = { name: string | null; prefix: string; suffix: string }
type LayoutRow = { left: Item[]; right: Item[] } | 'blank'

function parseLine(template: string): LayoutRow {
  if (template.trim() === '') return 'blank'
  const at = template.indexOf('||')
  return at < 0
    ? { left: parseSide(template), right: [] }
    : { left: parseSide(template.slice(0, at)), right: parseSide(template.slice(at + 2)) }
}

// 區塊之間的空白由 │ 取代，所以文字開頭（前綴）與結尾（後綴）多餘的空白去掉
function parseSide(text: string): Item[] {
  const items: Item[] = []
  let last = 0
  for (const m of text.matchAll(/\{([^}]*)\}/g)) {
    const prefix = text.slice(last, m.index).replace(/^\s+/, '')
    items.push({ name: (m[1] ?? '').trim(), prefix: prefix.trim() ? prefix : '', suffix: '' })
    last = m.index + m[0].length
  }
  const tail = text.slice(last).replace(/\s+$/, '')
  const lastItem = items[items.length - 1]
  if (tail.trim()) {
    if (lastItem) lastItem.suffix = tail
    else items.push({ name: null, prefix: tail.trim(), suffix: '' })
  }
  return items
}

// 區塊不顯示時（例如不在 git repo 裡），黏著它的文字也一起拿掉
function blocks(items: Item[], s: Snapshot, o: Options): Block[] {
  return items.flatMap((it, i): Block[] => {
    const key = String(i)
    if (it.name === null) return [{ key, segs: [{ text: it.prefix }] }]
    const b = block(it.name, s, o)
    if (!b) return []
    const segs = [
      ...(it.prefix ? [{ text: it.prefix }] : []),
      ...b.segs,
      ...(it.suffix ? [{ text: it.suffix }] : []),
    ]
    return [{ key, segs }]
  })
}

const errorBlock = (text: string): Block => ({ key: 'error', segs: [{ text, color: 'red' }] })

// 各區塊的內容；回傳 null 表示這次不顯示（例如不在 git repo 裡）
function block(name: string, s: Snapshot, o: Options): Block | null {
  switch (name) {
    case 'repo': {
      if (!s.repo) return null
      const segs: Seg[] = [{ text: s.repo.project }]
      if (s.repo.branch) {
        segs.push({ text: ` (${s.repo.branch}` })
        if (s.repo.isDirty) segs.push({ text: '*', color: 'yellow' })
        segs.push({ text: ')' })
      }
      return { key: name, segs }
    }
    case 'model':
      return {
        key: name,
        segs: [
          { text: s.model ? modelName(s.model) : '--' },
          ...(s.effort ? [{ text: ` (${s.effort})`, dim: true }] : []),
        ],
      }
    case 'context': {
      const pct = s.tokens != null && s.window ? Math.round((s.tokens / s.window) * 100) : null
      return {
        key: name,
        segs: [
          { text: s.tokens == null ? '--' : tokens(s.tokens) },
          { text: ` / ${s.window ? tokens(s.window) : '--'}`, dim: true },
          ...(pct == null
            ? []
            : pct >= 70
              ? [{ text: ` ${pct}%`, color: pct >= 85 ? 'red' : 'yellow' }]
              : [{ text: ` ${pct}%`, dim: true }]),
        ],
      }
    }
    case 'cache': {
      const left = cacheLeft(s.cacheExpiresAt, s.now)
      if (left == null) return { key: name, segs: [{ text: 'cache --', dim: true }] }
      if (left <= 0) return { key: name, segs: [{ text: 'cache ', dim: true }, { text: 'exp.', color: 'red' }] }
      const text = left < 60_000 ? '<1m' : `${Math.floor(left / 60_000)}m`
      const isWarn = left <= o.cacheWarnMinutes * 60_000
      return { key: name, segs: [{ text: 'cache ', dim: true }, isWarn ? { text, color: 'yellow' } : { text }] }
    }
    case 'cost':
      return {
        key: name,
        segs: [{ text: 'cost ', dim: true }, { text: s.costUsd == null ? '--' : money(s.costUsd) }],
      }
    case 'status':
      return {
        key: name,
        segs: [s.isWorking ? { text: '● thinking', color: 'yellow', bold: true } : { text: '○ idle', color: 'green' }],
      }
  }
  const win = WINDOWS.find(([, label]) => label === name)
  if (win) {
    const [kind, label] = win
    const l: SessionRateLimit | undefined = (s.limits ?? []).find(x => x.kind === kind)
    if (!l) return { key: name, segs: [{ text: `${label} --`, dim: true }] }
    const reset = resetText(kind, l.resetsAt)
    return {
      key: name,
      segs: [
        { text: `${label} `, dim: true },
        { text: `${Math.round(l.percentUsed)}%`, color: levelColor(l.percentUsed) },
        ...(reset ? [{ text: ` ⟳ ${reset}`, dim: true }] : []),
      ],
    }
  }
  // 拼錯的名稱照樣顯示出來，方便發現設定打錯
  return { key: name, segs: [{ text: `{${name}}?`, color: 'red' }] }
}

type Seg = { text: string; dim?: boolean; color?: string; bold?: boolean }
type Block = { key: string; segs: Seg[] }
type Row = { left: Block[]; right: Block[] }

const SEP = ' │ '
// 左右兩群之間至少留的空白
const GAP = 2

// 終端機欄寬：全形字（CJK、全形符號）佔兩格，其他一格
function cellWidth(text: string): number {
  let w = 0
  for (const ch of text) {
    const c = ch.codePointAt(0) ?? 0
    w +=
      (c >= 0x1100 && c <= 0x115f) ||
      (c >= 0x2e80 && c <= 0xa4cf) ||
      (c >= 0xac00 && c <= 0xd7a3) ||
      (c >= 0xf900 && c <= 0xfaff) ||
      (c >= 0xfe30 && c <= 0xfe4f) ||
      (c >= 0xff00 && c <= 0xff60) ||
      (c >= 0xffe0 && c <= 0xffe6) ||
      (c >= 0x20000 && c <= 0x3fffd)
        ? 2
        : 1
  }
  return w
}

const blockWidth = (b: Block) => b.segs.reduce((n, g) => n + cellWidth(g.text), 0)
const lineWidth = (bs: Block[]) =>
  bs.reduce((n, b) => n + blockWidth(b), 0) + Math.max(0, bs.length - 1) * SEP.length

// 依序把區塊塞進一行，塞不下就換行；單一區塊比整行寬時獨佔一行，由 Text 截斷
function pack(blocks: Block[], cols: number): Block[][] {
  const lines: Block[][] = []
  let cur: Block[] = []
  for (const b of blocks) {
    if (cur.length && lineWidth([...cur, b]) > cols) {
      lines.push(cur)
      cur = []
    }
    cur.push(b)
  }
  if (cur.length) lines.push(cur)
  return lines
}

// 左群（專案、模型、context、花費、狀態）靠左，右群（5h／7d 額度與重置時間）靠右。
// 放得下就同一行；放不下時右群接在左群最後一行的右邊，再不行就自成一行（仍靠右）
function layout(left: Block[], right: Block[], cols: number): Row[] {
  const l = pack(left, cols)
  const rightW = lineWidth(right)
  const last = l[l.length - 1] ?? []
  if (lineWidth(last) + GAP + rightW <= cols) {
    return [...l.slice(0, -1).map(left => ({ left, right: [] })), { left: last, right }]
  }
  return [
    ...l.map(left => ({ left, right: [] })),
    ...pack(right, cols).map(right => ({ left: [], right })),
  ]
}
