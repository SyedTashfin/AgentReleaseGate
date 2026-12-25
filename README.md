# Agent Release Gate

**Automated tests for AI agents that take actions.**

An AI support agent can refund the wrong order or skip an approval. Test it against a simulated store before changing its model, prompts or tools in production.

For example, an agent tries to cancel and refund an order without customer confirmation. The sandbox refuses; the release test fails because the agent attempted an unauthorized action. No real money moves.

## How it works

1. **Run:** give the agent a test task and simulated business tools.
2. **Check:** code inspects what the agent tried and what actually changed. The AI is the system under test, not the judge.
3. **Decide:** a passing or failing report lets developers block a regression in CI.

## Try it

- **[Browser demo](https://syedtashfin.github.io/AgentReleaseGate/):** replay 12 recorded test cases; no installation or API key.
- **[Run locally](docs/quickstart.md):** reproduce a scripted pass and failure; no model required.
- **[Connect your agent](integrations/agenttwin/external_client/README.md):** safely connect an operator-started candidate to 11 access scenarios via MCP or a local client. The [retail adapter](docs/hermes-candidate-trial.md) is also available.
- **[Read a release report](docs/reporting.md):** inspect verified expected vs. observed actions and effects in a terminal or CI. See [a real blocked-case report](examples/reports/access-cross-owner-regression.md).

The recorded scripted suite detected seven regressions. [Real local-model injection trials](docs/tool-data-injection.md) expose failures as well as successes. [Native Inspect ReAct](docs/inspect-runtime.md) has both scripted and real local-model runs; full model-driven Hermes evaluation remains unverified. Experimental only, not a production safety guarantee.

[Enterprise access qualification](integrations/agenttwin/README.md) is a separate, experimental scripted study using AgentTwin’s simulator. It demonstrates how release policy rejects incomplete evidence, refused unauthorized attempts and provider overruns. A separate scripted MCP SDK client qualified 11/11 reviewed workflow cases; an unsafe scripted client qualified 10/11 and was blocked. This is connection and workflow-contract evidence, not a fully model-driven agent evaluation.

[Evaluation results](docs/evaluation-results.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [Trial feedback](https://github.com/SyedTashfin/AgentReleaseGate/issues/new?template=trial-feedback.yml) · [License](LICENSE)
