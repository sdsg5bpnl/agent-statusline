export type Limit = { kind: string; percentUsed: number; resetsAt?: string }

export type Repo = { project: string; branch: string | null; isDirty: boolean }

export type Snapshot = {
  model: string | null
  effort: string | null
  tokens: number | null
  window: number | null
  limits: Limit[]
  repo: Repo | null
  isWorking: boolean
  costUsd: number | null
  // prompt cache 到期時間與上次寫入的時間（$.clock.now() 的毫秒），狀態列用兩者相減算倒數
  // 目前模型的 prompt cache 到期時間；這個模型還沒有 cache 時是 null
  cacheExpiresAt: number | null
  // 各模型（去掉 [1m] 等後綴）最後一次請求的 cache 到期時間
  cacheByModel: Record<string, number>
  now: number | null
}

// ~/.claude/statusline.json 的原文；text 為 null 表示沒有這個檔案，isRead 為 false 表示還沒讀過
export type LayoutFile = { text: string | null; isRead: boolean }

declare module 'claude-code' {
  interface PluginState {
    'statusline': { snap: Snapshot; layout: LayoutFile }
  }
}
