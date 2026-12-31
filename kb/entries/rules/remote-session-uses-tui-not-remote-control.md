---
name: "remote-session-uses-tui-not-remote-control"
description: "Start Mac agents with remote-session --agent tui --agent-cmd 'claude --permission-mode auto' --detach, never --agent claude: Remote Control is controlled by the Claude app and does not work for a session started over ssh."
type: feedback
tags: [remote-session, mac, remote-control, agents]
status: active
---

Start an agent on the remote Mac with the `tui` adapter, not with Remote Control: `remote-session start ... --agent tui --agent-cmd 'claude --permission-mode auto' --detach`.

**Why:** 2026-12-31: a session started over ssh with `--agent claude` printed a Remote Control URL, but Remote Control is controlled by the Claude app and the session was not usable. The `tui` session ran the same brief to the end.

**How to apply:** Read the result from the tmux pane (`capture-pane`) a few times at most, then end the session and run `remote-session clean <id>`. Do not give the user a Remote Control URL.

## Related

- [[2026-12-19-cross-machine-agent-coordination-pinned]]
