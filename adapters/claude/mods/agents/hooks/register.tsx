import type { Register } from 'claude-code'

import { buildRow } from './row'

export const register: Register = on => {
  on('ui.render', { component: 'AgentRow' }, async ($, e, next) => {
    try {
      const now = await $.clock.now()
      const body = buildRow(e.props, now, e.props.columns)
      return next({ ...e, props: { ...e.props, body } })
    } catch {
      return next(e)
    }
  })
}
