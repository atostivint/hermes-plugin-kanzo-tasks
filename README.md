# kanzo-tasks

Agent-side tools for the user's Kanzo board, with a per-project capability map.
This is **not** the `kanzo-board` catalog plugin: that one is a Desktop sidebar
page with no tools or hooks.

## Why

The raw Kanzo MCP server already exposes ten tools to every session, including
`delete_task` and `create_project`. This plugin gives the agent a smaller,
gated surface: a project must be explicitly enabled, and each tool checks the
capability before touching the board. The rule is code, not prompt text.

## Tools (toolset `kanzo`)

- `kanzo_projects` — list enabled projects.
- `kanzo_list`, `kanzo_get` — require `read`.
- `kanzo_create` — requires `create`.
- `kanzo_comment` — requires `comment`.
- `kanzo_update` — requires `update`.
- `kanzo_next` — requires the project to be in `dispatch_projects`; claims the top todo task and moves it to doing.
- `kanzo_run` — same gate; claims one task, runs a Hermes worker with that project's configured model/provider, then moves the task to `review` with a handoff comment.

There is no delete tool and no project-creation tool. Dispatch is opt-in per
project and never inferred from the capability list.

## Configuration

```
projects:
  - "el-iris-skills:read,create,comment"
default_project: "el-iris-skills"
dispatch_projects:
  - "iris-agent:hy4-flash@opencode-go"
dispatch_timeout: 900
board_url: "YOUR_KANZO_MCP_URL"
```

Capabilities: `read`, `create`, `comment`, `update`. Empty
`projects` means the agent can do nothing on the board. A tool call naming a
project that is not enabled returns a refusal string. `dispatch_projects` is
the only dispatch gate: a project absent from it cannot be dispatched even if
it is enabled for other tools. Each entry pins the exact model and provider
used by `kanzo_run`. `default` (or an empty side) means the worker inherits
the profile's current model/provider — no `-m` / `--provider` flag is passed.
Pinning a model is more reproducible; `default` follows later config changes.

To stop the raw MCP tools from bypassing the gate, filter them on the server:
`mcp_servers.kanzo.tools.exclude` should list `delete_task`, `create_project`,
`link_repo`, `update_task` and `next_task` while this plugin is active. Verify
the effective tool list before relying on it.

## Tests

`python3 tests/test_gating.py` — eight tools registered, allowed calls pass,
missing capability and wrong-project calls refuse. No network, no live config.

## Install

Validate with `hermes plugins doctor <dir>` before enabling. Enable adds the
tools for **new sessions**; a gateway restart is not needed for the tools
themselves. Disable removes them on the next session.
