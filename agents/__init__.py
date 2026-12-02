"""AI-native agents (Phase 0): a small, auditable agent runtime.

- ``runtime``: the loop that runs an agent with limits, a stop switch and a recorded
  step for every model call and tool call.
- Each agent (e.g. ``scout``) is a versioned prompt plus a set of tools. Tools wrap
  the existing permission-checked services, so an agent can never do more than the
  person it runs for. Agents only *propose*; people approve.
"""
