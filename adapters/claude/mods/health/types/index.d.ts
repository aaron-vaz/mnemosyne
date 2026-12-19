// The contract must be self-contained, so the parsed files are held as
// opaque values here and narrowed to Snapshot and Insights in register.tsx.
declare module 'claude-code' {
  interface PluginState {
    'mnemosyne-health': {
      snapshot: object | null
      insights: object | null
      tab: 'health' | 'usage' | 'kb' | 'reviewer'
      showNever: boolean
    }
  }
}
