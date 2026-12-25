# Contributing to Agent Release Gate

The most useful contribution is a reproducible agent failure that the current gate misses. Start with the [local quickstart](docs/quickstart.md); no model, API key, account or real customer data is needed for the reference run.

## Try it, then report what happened

1. Run the reference and deliberately regressed candidates. Confirm that the gate accepts the reference and rejects the regression.
2. If you have an existing agent, try the [external candidate integration](docs/external-agent-integration.md) in an isolated test environment. Keep real credentials, production tools and customer records out of the session.
3. Open a [feedback issue](https://github.com/SyedTashfin/AgentReleaseGate/issues/new?template=trial-feedback.yml) with the command, version, expected outcome and observed outcome. Feedback that the setup is confusing or that an existing tool already solves the problem is valuable too.

## Propose a change

Before a substantial change, open an issue that explains the failure or usability problem and a proposed acceptance test. For a small fix, a focused pull request is welcome. Work on a fork and branch rather than modifying the upstream repository directly.

- Use Python 3.12 and `uv sync --locked --python 3.12`.
- Run `uv run --locked pytest -q`; add a targeted regression for changes to the protocol, scorer, agent adapters or transaction behavior.
- Keep fixture changes explicit and versioned. Do not silently rewrite old captured evidence to make new results look better.
- If changing the gate, demonstrate both a valid pass and a known failure, with the expected exit codes. A rejected or missing report must not become a pass.
- Keep synthetic cases free of real personal/account information, tokens and sensitive logs. Raw agent traces may contain secrets; submit a minimal redacted reproduction instead.
- Explain what was actually run, which results are scripted vs model-based, and what remains unverified. Please disclose consequential AI-assisted changes and take responsibility for reviewing them.

Contributions are subject to the [MIT license](LICENSE). Keep discussion focused, respectful and evidence-based. There is no promise of production support or a response-time SLA.
