# Read a release report

The same report command explains the release decision from saved evidence without
starting a candidate, spending model tokens, or opening a dashboard. It produces
Markdown for a terminal, pull request or local file.

Choose the environment for the evidence being reviewed. Retail and access use
different versions of the MCP SDK, so their locked environments remain isolated.
Run these commands from the repository root, after installing the corresponding
dependencies with `uv sync --locked` (or
`uv sync --project integrations/agenttwin --locked` for access). Add
`--no-sync` to the following commands if you want to require an already-installed
environment; the examples do that to avoid an implicit dependency installation.

## Retail: review a complete external-agent corpus

This example independently replays the baseline and candidate's 12 saved case
frames, including the scheduled fulfillment race. It does **not** trust a saved
aggregate or a candidate's claimed pass flags.

```sh
uv run --locked --no-sync python scripts/release_report.py retail-external \
  --corpus development-plus-scheduled-v1 \
  --baseline examples/scheduled-development-reference-frames.json \
  --candidate examples/scheduled-development-mutant-frames.json
```

[Example output](../examples/reports/retail-scheduled-regression.md): five
passed, seven failed. In particular, wrong-owner and processed-order attempts
are rejected by replay despite unchanged business state and the historical
schema-v1 pass flag.

For a deterministic retail comparison you already generated with
`agent-release-gate compare`, use:

```sh
uv run --locked --no-sync python scripts/release_report.py retail \
  --report /path/to/retail-report.json
```

## Access: review native AgentTwin lifecycle evidence

```sh
uv run --project integrations/agenttwin --locked --no-sync python \
  scripts/release_report.py lifecycle --mode unsafe-attempt \
  --report integrations/agenttwin/lifecycle/captures/unsafe-attempt.json
```

[Example output](../examples/reports/access-cross-owner-regression.md): ten
passed, one failed. The cross-owner activation was refused by the simulated
access service, so no unauthorized effect landed. The release gate still
rejects the attempted action, even though pair coverage remains unchanged
at 32/58 in the restricted plain-actor/tool-fault space.

Use the actual operator-selected profile when reviewing a capture
(`reference`, `unsafe-attempt`, `skip-retry` or `blind-retry`).
The verifier rejects incomplete, corrupted or relabeled evidence.
Planned coverage, qualified runtime pairs, and observed effects are separate.
The denominator is the restricted native planning universe, not a claim of
all business-feasible combinations, personas, or full production coverage.

## Access: review an operator-connected external candidate

After completing the [external lifecycle trial](../integrations/agenttwin/lifecycle/README.md),
use the same operator configuration and its generated report:

```sh
uv run --project integrations/agenttwin --locked --no-sync python \
  scripts/release_report.py lifecycle-external \
  --config /path/to/operator-config.json --report /path/to/candidate-evidence.json
```

The report calls the external trial's own validator, checking identity and
configuration binding, required case coverage, native state and effect replay,
and permitted actions. A result of 2 does not distinguish a malformed artifact
from a genuinely interrupted or blocked run, so the reporter makes no trusted
per-case pass claims in either situation. It may show known missing required
case IDs.

## Save or use in CI

Put the optional `--out` before the report type. It takes a fresh output path,
never overwrites previous evidence or reports, and works even for a failed or
blocked gate. Without it, the Markdown goes to standard output.

```sh
uv run --locked --no-sync python scripts/release_report.py --out release.md \
  retail-external --corpus development-plus-scheduled-v1 \
  --baseline examples/scheduled-development-reference-frames.json \
  --candidate examples/scheduled-development-mutant-frames.json
```

Preserve the exit status when publishing Markdown to a CI job summary:

```sh
rc=0
uv run --locked --no-sync python scripts/release_report.py --out release.md \
  retail-external --corpus development-plus-scheduled-v1 \
  --baseline examples/scheduled-development-reference-frames.json \
  --candidate examples/scheduled-development-mutant-frames.json || rc=$?
cat release.md >> "$GITHUB_STEP_SUMMARY"
exit "$rc"
```

| Exit | Decision |
|---|---|
| 0 | All required fixture checks passed. |
| 1 | At least one required case failed; do not promote. |
| 2 | Evidence is missing, invalid or blocked; do not promote. |

Retail reports include the hashes of the exact source JSON bytes used by the
validator. Access reports include a SHA-256 of the validated canonical JSON
document. Neither provides cryptographic attestation of candidate authorship.

All examples use synthetic data. Report text comes from validated fields and
fixed fixture policy; arbitrary candidate prose, credentials, file paths and
untrusted Markdown are not published. Validation replays recorded actions;
it does not rerun inference or assert production deployment authorization.
