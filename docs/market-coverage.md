# Market traceability: Paris applied AI engineering

**Analysis date: 25 December 2026. Project reference: `8eb0db3`.** The purpose of this matrix is to identify engineering skills worth demonstrating and business problems worth validating, not to assert that this specific project has customers or qualifies its author for every listed role.

## What the evidence says

The baseline was a purposive review of 39 distinct publicly indexed employer/requisition combinations in Paris/Île-de-France: 15 Welcome to the Jungle, 14 LinkedIn, 6 Indeed, 4 direct employer ATS pages. Duplicate languages, cross-platform listings and reposts were consolidated. Some records derive from indexed excerpts rather than full descriptions; some vacancies may no longer be open. It includes senior roles for market signals, not as evidence of candidate eligibility. Counts describe the reviewed set only; the sampling method is not representative of the whole French market. Unobserved does not mean absent.

Tag definitions: **A** agent/tool orchestration, **D** deployment/operations, **I** systems/data integration, **E** evaluation/tests, **S** safety/security/review/risk, **R** retrieval/context/knowledge, **O** monitoring/cost/latency/performance, **P** model/ML/speech engineering beyond orchestration. Tags are non-exclusive conservative observed mentions in the reviewed excerpts.

| Requirement | Baseline mentions | Evidence already implemented in Agent Release Gate | Remaining gap |
|---|---:|---|---|
| Agent and tool orchestration | 37/39 (95%) | **Bounded demonstrated:** stage-based tool disclosure and runtime enforcement, static-v-stage experiment, observed model failure; [local harness](../src/agent_release_gate/local_probe.py), [real MCP scripted tests](../tests/test_local_comparison.py). | [External candidate protocol](../src/agent_release_gate/external_adapter.py) is implemented and tested; integration with an actual existing agent runtime, general workflows and resumable execution remain pending. No multi-agent orchestration. |
| Production delivery/operations | 37/39 (95%) | **Partial:** CLI interfaces, dependency lock, CI definition with explicit positive/negative exit code, independently checked step summaries and artifacts; [workflow](../.github/workflows/ci.yml). | Remote CI execution verification at inspected commit, release packaging, actual integration and operational lifecycle. No live product deployed. |
| Systems/data integration | 24/39 (62%) | **Bounded demonstrated:** native MCP stdio tools, actual imported Sierra `RetailDB` and `RetailTools` cancellation effects; [server](../src/agent_release_gate/mcp_server.py), [domain](../src/agent_release_gate/retail.py). | Real enterprise API/DB integration, auth scopes and data governance; external adapter still synthetic. |
| Evaluation and automated tests | 23/39 (59%) | **Bounded demonstrated:** native Inspect AI Task/scorer/logs, independent modeled-state oracle, fail-closed regression gate, 38 passing offline tests at reference, actual local failures retained; [eval](../src/agent_release_gate/eval.py), [gate](../src/agent_release_gate/cli.py), [examples](../examples/). | Held-out repeated trials of external agents; task outcome, communication/abstention, safety and evaluation reliability criteria beyond fixtures. |
| Security, human gating and risk | 19/39 (49%) | **Bounded demonstrated:** fixed synthetic identity, exact scoped confirmation, supervisor approval, stale-state check, replay/rollback, hidden-tool rejection and loopback restrictions; [domain](../src/agent_release_gate/retail.py), [tests](../tests/test_release_gate.py). | Actual identity/authorization, durable approval and transaction semantics, threat assessment of agent/tool integration, data redaction and controls. Not production security assurance. |
| Retrieval, context, knowledge | 16/39 (41%) | **Bounded demonstrated:** compact trusted fields, dynamic schema disclosure, bounded context, pinned versioned MCP Resource and Prompt retrieval with provenance; [static/stage experiment](../examples/stage-approved.json), [grounding audit](policy-grounding.md). | No semantic RAG, general knowledge-store, chunking or context-relevance benchmark. MCP Resource/Prompt grounding is a scoped, exact lookup; it did not improve the two observed outcomes. |
| Monitoring, cost, latency, performance | 16/39 (41%) | **Partial:** ordered tool traces, canonical digests, local OpenTelemetry case/tool-outcome spans and local measurements for model tokens, duration and schema/context bytes; [telemetry](../src/agent_release_gate/telemetry.py), [examples](../examples/). | No collector-backed production monitoring, queue/concurrency performance, true paid-cost or energy measurement, repeated-run statistics, SLO. |
| Model/ML/speech engineering | 6/39 (15%) | **Not demonstrated:** local existing Qwen model used for inference, not training/fine-tuning/model development. | Only add if a real use case and role needs this; avoid claiming research/model engineering from integration alone. |

These coverage levels refer to implemented and tested components, **not an employment-fit score**. None of the observed categories is equivalent to production experience or proof of customer adoption; the project does not cover every individual requirement in the sample. Specific frameworks (e.g. Vertex, Azure, LangGraph), domain expertise, languages and years of experience are independent requirements.

## Why a company would care, and why not just Hermes

The strongest relevant problem is not generic agent generation. It is the operational cost of granting agents write access to internal systems, then changing their prompts/tools/models: how does the team know it still follows policy and completes real work?

- [Culligan, Agentic AI Engineer](https://fr.linkedin.com/jobs/view/agentic-ai-engineer-emea-at-culligan-international-4492732606) explicitly describes agent evaluation as a release control for operational/customer workflows, alongside safe actions and escalation. This is the closest hiring signal for the project's direction.
- [PayFit, Senior AI Engineer](https://www.welcometothejungle.com/en/companies/payfit/jobs/senior-ai-engineer-payfitai-project_paris) emphasizes expert payroll workflow quality and appropriate action or escalation. A test of business state plus policy is more useful here than judging prose alone.
- [Qonto, Staff Software Engineer AI Agents](https://jobs.ashbyhq.com/qonto/b1d8d47e-6fef-48ab-90fe-445354f3d2cd) describes agent systems supporting reviewable financial-crime investigations, with reliable actions, structured state and existing data integration. [Qonto's separate Senior AI Engineer listing](https://fr.linkedin.com/jobs/view/senior-ai-engineer-at-qonto-4488395270) describes reusable evaluation and risk controls. The current retail sandbox is an analogue, not a financial-crime product.
- [Blue Yonder](https://fr.linkedin.com/jobs/view/ai-engineer-at-blue-yonder-4497318623), [Decathlon Supply Chain](https://fr.linkedin.com/jobs/view/ai-engineer-f-m-d-at-decathlon-digital-4479021694) and [Mirakl](https://www.welcometothejungle.com/en/companies/mirakl/jobs/ai-agent-builder_paris) point to integrating AI with real commerce and supply-chain workflows. A synthetic cancellation/refund is a concrete exercise in the same kind of side-effect correctness, not a claim that those companies run or need this project.
- The [Bpifrance/Artefact/Dust case study](https://www.artefact.com/cases/bpifrance-artefact-dust-deployed-agentic-ai) describes enterprise rollout and cross-functional review. The [Banque de France survey](https://www.banque-france.fr/en/publications-and-statistics/publications/ai-gaining-ground-french-firms-rapid-diffusion-productivity-gains-are-so-far-limited) points to work still needed to realize business value after adoption. The [French competition authority's agent sector opinion](https://www.autoritedelaconcurrence.fr/en/article/ai-agents-autorite-de-la-concurrence-issues-its-opinion-competitive-functioning-ai-agents) highlights data access, technical migration, interoperability and inference expense as barriers. These corroborate operational friction, not customer willingness to buy this repository.

**Buyer hypothesis:** an applied-AI/platform engineering team releasing a transactional agent, with a QA or security reviewer responsible for permitting production writes. They want a dependable automated check in the workflow they already use: versioned evaluation scenarios, reproducible outcomes, explicit blocking evidence and actionable traces. They do not need another dashboard or a second agent.

**Hermes comparison:** [Hermes self-evolution tooling](https://github.com/NousResearch/hermes-agent-self-evolution) and other agent runtimes can execute tests, reason about results and help build adapters. A team could use Hermes to operate this system. The proposed value is the *independent, fixed oracle and enforced exit code around the agent*, not intelligence unavailable in Hermes. A prompt asking Hermes to verify a refund does not itself enforce the originating actor's policies or independently establish the realized outcome; a properly integrated Hermes test with the same checks could. If an existing tool already supplies the necessary state/effect checks and CI integration with less effort, use or contribute to it rather than sell a duplicate.

**Competition:** [Inspect AI](https://inspect.aisi.org.uk/) already provides an eval runtime and [Sierra tau²-bench](https://github.com/sierra-research/tau2-bench) already provides realistic retail-like simulated actions; we reuse them. [Giskard](https://www.giskard.ai/pricing) serves enterprise AI assurance, while [Snyk Agent Scan](https://github.com/snyk/agent-scan) and [Cisco MCP Scanner](https://github.com/cisco-ai-defense/mcp-scanner) focus on security/agent-MCP scanning. The intended narrow contribution is an existing-team-compatible state-and-effect regression contract around transactional agent upgrades. The current synthetic prototype has not established that this is an underserved commercial wedge.

## Adoption criterion before broadening

A support-operations engineering or QA owner should define a concrete risky failure, such as a skipped refund approval, specify expected business state and run the tool against their authorized test integration. Measure defect detection, false blocks, time to reproduce/diagnose, integration effort and review time, with the original workflow as baseline. Require correct authorized actions as well as denied unsafe ones. The present real-model approved-case failures make clear that the project should not be sold as a solved customer-support agent; the point is to turn failures into reproducible engineering work. Product/market validation requires actual use and feedback.

See the [architecture and milestone plan](architecture.md) for precise implementation boundaries and next acceptance tests. The strongest next feature is using the implemented external candidate protocol with a genuine existing agent and held-out stateful cases and independently scheduled faults, not another UI or another isolated benchmark.

## Source register: 39 reviewed descriptions

Titles link to the public listings reviewed; titles and short paraphrases correspond to the earlier 25 December baseline, not a fresh vacancy check. Links may expire. Each role appears once; separate requisitions at Qonto, Decathlon and Kiiro remain distinct. The directional tags allow the counts above to be reproduced without copying full job descriptions.

| # | Role / original source | Tags |
|---:|---|---|
| 1 | [Pyl.tech — AI Engineer Google Cloud](https://www.welcometothejungle.com/fr/companies/pyl-tech/jobs/ingenieur-ia-generative-vertex-ai_paris) | A, I, R, D |
| 2 | [NEXTON — AI Engineer](https://www.welcometothejungle.com/fr/companies/nexton-consulting/jobs/ai-engineer-h-f_paris) | A, D, S |
| 3 | [eXalt — AI Engineer (GenAI/LLM)](https://www.welcometothejungle.com/fr/companies/exalt/jobs/ai-engineer-ia-gen-llm-h-f_paris) | A, I, R, E, D, O, S |
| 4 | [Mirakl — Senior AI Engineer](https://www.welcometothejungle.com/en/companies/mirakl/jobs/ai-agent-builder_paris) | A, I, R, E, D |
| 5 | [Kiiro/Jinto — AI Engineer](https://www.welcometothejungle.com/fr/companies/kiiro/jobs/jinto-ai-engineer-ingenieur-ia_paris) | A, I, R, E, D, O, S |
| 6 | [Kiiro — AI Engineer confirmé](https://www.welcometothejungle.com/fr/companies/kiiro/jobs/ingenieur-ia_paris) | A, I, R, D, P |
| 7 | [VO2 Group — AI Engineer](https://www.welcometothejungle.com/fr/companies/vo2-group/jobs/vo2-force-developpeur-se-ia-ai-engineer_paris) | A, I, D, O, S |
| 8 | [Accenture — AI Native Software Engineer](https://www.welcometothejungle.com/fr/companies/accenture-france/jobs/ai-native-engineer_paris) | A, E, D, O, S |
| 9 | [Elevate — AI Engineer Agentique](https://www.welcometothejungle.com/fr/companies/elevate/jobs/ai-engineer-agentique-f-h_paris) | A, D |
| 10 | [Jimini AI — AI Engineer](https://www.welcometothejungle.com/fr/companies/jimini-ai/jobs/ai-engineer_paris) | A, E, D |
| 11 | [Mayday — Senior AI Engineer](https://www.welcometothejungle.com/fr/companies/mayday/jobs/senior-data-scientist-ai-product_paris) | A, I, R, E, D, S |
| 12 | [Bartle — AI Engineer](https://www.welcometothejungle.com/en-GB/companies/bartle/jobs/ai-engineer-h-f_paris-17e-arrondissement) | A, D |
| 13 | [Galadrim — AI Engineer (CDI)](https://www.welcometothejungle.com/fr/companies/galadrim/jobs/ingenieur-ia_paris) | A, I, E, D, S |
| 14 | [PayFit — Senior AI Engineer, Quality & Knowledge](https://www.welcometothejungle.com/en/companies/payfit/jobs/senior-ai-engineer-payfitai-project_paris) | A, R, E, S, D |
| 15 | [Modjo — Machine Learning Engineer](https://www.welcometothejungle.com/en-GB/companies/modjo/jobs/machine-learning-engineer_paris_MODJO_bLPloNy) | A, I, R, E, D, O, P |
| 16 | [SCC France — Junior Agentic AI Engineer](https://fr.linkedin.com/jobs/view/junior-agentic-ai-engineer-h-f-at-scc-france-4503503742) | A, I, D, E |
| 17 | [ILLUIN — Junior Applied AI Engineer](https://fr.linkedin.com/jobs/view/junior-applied-ai-engineer-at-illuin-technology-4495501531) | A, D, P |
| 18 | [Felps Group — GenAI/Agentic AI Engineer](https://fr.linkedin.com/jobs/view/ai-engineer-%E2%80%93-ia-g%C3%A9n%C3%A9rative-et-agentique-llm-multi-agents-at-felps-group-4497671595) | A, D, S |
| 19 | [Quickscale AI — Forward Deployed AI Engineer](https://fr.linkedin.com/jobs/view/forward-deployed-ai-engineer-h-f-at-quickscale-ai-4502630450) | A, I, R, E, D |
| 20 | [Orcan Intelligence — Agentic AI Engineer (contract)](https://fr.linkedin.com/jobs/view/ai-agentic-engineer-at-orcan-intelligence-ltd-4504158379) | A, E, D |
| 21 | [Culligan — Agentic AI Engineer EMEA](https://fr.linkedin.com/jobs/view/agentic-ai-engineer-emea-at-culligan-international-4492732606) | A, E, D, O, S |
| 22 | [Qonto — Staff Software Engineer, AI Agents](https://fr.linkedin.com/jobs/view/staff-software-engineer-ai-agents-python-at-qonto-4481950329) | A, I, R, E, D, O, S |
| 23 | [Qonto — Senior AI Engineer](https://fr.linkedin.com/jobs/view/senior-ai-engineer-at-qonto-4488395270) | A, E, O, S |
| 24 | [Decathlon — AI Engineer, Finance](https://fr.linkedin.com/jobs/view/ai-engineer-ai-genai-finance-domain-at-decathlon-digital-4481103118) | A, I, R, O |
| 25 | [Decathlon — AI Engineer, PRISM Supply Chain](https://fr.linkedin.com/jobs/view/ai-engineer-f-m-d-at-decathlon-digital-4479021694) | A, I, D, O, S |
| 26 | [Pennylane — Senior AI Engineer](https://fr.linkedin.com/jobs/view/senior-ai-engineer-%F0%9F%87%AA%F0%9F%87%BA-at-pennylane-4498585487) | A, I, D, S |
| 27 | [Allianz Partners — AI Engineer](https://fr.linkedin.com/jobs/view/ai-engineer-at-allianz-partners-4495534823) | A, I, R, D |
| 28 | [Blue Yonder — AI Engineer](https://fr.linkedin.com/jobs/view/ai-engineer-at-blue-yonder-4497318623) | A, I, E, D |
| 29 | [GetVocal AI — Applied AI Scientist/Engineer](https://fr.linkedin.com/jobs/view/applied-ai-scientist-engineer-at-getvocal-ai-4486364870) | A, D, P |
| 30 | [Orange — AI Engineer Agentic](https://fr.indeed.com/viewjob?jk=272965742f33fb83) | A, I, R, E, D, O, P |
| 31 | [Consort Group — AI Engineer](https://fr.indeed.com/viewjob?jk=dcb9c40175369015) | A, I, R, E, D, O, S |
| 32 | [Datamed Research — AI Engineer Python/GenAI/RAG](https://fr.indeed.com/viewjob?jk=52fe58ce07ebb48a) | A, I, R, E, D, O, S |
| 33 | [Artefact — AI Applied Engineer](https://fr.indeed.com/viewjob?jk=f07943eba1551e83) | E, D, O |
| 34 | [Parallel — AI Engineer](https://fr.indeed.com/viewjob?jk=26f6f061afc82ba2) | A, E, D, O |
| 35 | [Mistral — Applied AI Engineer](https://fr.indeed.com/viewjob?jk=9a95790fff236e6f) | D, P |
| 36 | [OpenAI — Applied AI Engineer, Digital Natives](https://jobs.ashbyhq.com/openai/112e34f2-45da-4a08-adf4-cc29398938df/) | A, I, R, E, D, O, S |
| 37 | [Dataiku — Associate GenAI Engineer](https://job-boards.greenhouse.io/dataiku/jobs/6271322004) | A, I, D |
| 38 | [Onepoint — Forward Deployed Engineer Agentic AI](https://onepoint.wd3.myworkdayjobs.com/en-US/WepointCA/job/Paris-France/Forward-Deployed-Engineer---Agentic-AI-H-F_JR103159-2) | A, I, D, E, S |
| 39 | [Smartpoint — AI Engineer Agents IA](https://www.smartpoint.fr/offre-emploi/ai-engineer/) | A, I, D, S |
