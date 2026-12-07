# Working on AMR Stop Gate with Codex

Start with [AGENTS.md](AGENTS.md) for the repository instructions and [VISION.md](VISION.md) for the project scope. `AGENTS.md` is the file Codex discovers for repository guidance. [Codex AGENTS.md guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md)

## Give the task a measurable result

Identify the subsystem, the affected evidence, the expected verdict, and the command that should reproduce it. For example, ask for a regression test showing that a missing stop-source trace yields HOLD while an independently measured policy violation still blocks release.

## Review the result before merging

- Compare the patch to the expected change and run the relevant verification commands.
- For a release rule or telemetry change, inspect the evidence breakdown and check that the recorded inputs still match the claimed configuration and policy.
- Record which results came from unit fixtures, saved simulator recordings, fresh simulation, or a physical retest.
- Route a vulnerability or a potential false pass through the private reporting process. [Security policy](SECURITY.md)
