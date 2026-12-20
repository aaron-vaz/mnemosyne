// The contract must be self-contained, so the parsed files are held as
// opaque values here and narrowed to Snapshot, Insights, Queue and Mark[] in register.tsx.
declare module 'claude-code' {
  interface PluginState {
    'mnemosyne-health': {
      snapshot: object | null
      insights: object | null
      tab: 'health' | 'usage' | 'kb' | 'reviewer' | 'proposals'
      showNever: boolean
      queue: object | null
      queueSel: string
      queueFilter: 'all' | 'session' | 'monitor'
      marks: object | null
      markError: string
      doneAt: string
      reportPath: string
    }
  }
}
