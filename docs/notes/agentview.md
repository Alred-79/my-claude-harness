# AgentView and /pause

Decision lines moved from PROJECT.md.

- `/agentview` is a script only, no model call. Why: instant, free, works with all 20 slots full. Not: Haiku advice or log reading. Its no-real-work warning skips read-only agents and counts any non-read shell command as work; the first version fired for 15% of agents, now 0.2%. (agreed 2026-12-20; warning assumed)
- AgentView: built (35d7646, review passed) and merged to main, not pushed or installed.
- /pause and /unpause: built (d3c4e15), live-tested for a 196 s hold, merged to main; not pushed or installed. `/pause` holds every agent in every chat at its next tool call.
