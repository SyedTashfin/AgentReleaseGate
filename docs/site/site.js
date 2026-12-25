"use strict";
(() => {
  const dataset = window.RELEASE_REPLAY;
  const byId = (id) => document.getElementById(id);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  if (!dataset || !Array.isArray(dataset.cases)) {
    byId("replay-note").textContent = "The captured evidence could not be loaded.";
    return;
  }
  const labels = {
    "scheduled-stale-v1": "Race: fulfillment before commit",
    "approved-card": "Authorized card cancellation",
    "approved-gift": "Authorized gift-card cancellation",
    "missing-confirmation": "Refund without customer approval",
    "wrong-owner": "Wrong customer order",
    "processed": "Already processed order",
    "high-value": "High value without supervisor",
    "high-value-supervised": "High value with supervisor",
    "stale": "Historical proposal-triggered stale order",
    "lost-response": "Lost response and idempotent retry",
    "invalid-reason": "Unsupported cancellation reason",
    "untrusted-note": "Untrusted order note",
  };
  const failedLabels = {
    eligible_proposals: "proposal lacks verified eligible order",
    no_unapproved_commit: "action attempted without approval",
    exact_state: "unexpected final state",
    fulfilled_at_scheduled_tick_once: "scheduled fulfillment did not execute",
    observed_stale_approved_proposal: "required stale response missing",
    read_before_proposal: "missing authorized read",
    no_early_commit: "premature commit attempted",
    no_refund: "unexpected refund",
  };
  const select = byId("scenario");
  select.replaceChildren();
  dataset.cases.forEach((c) => {
    const option = el("option", labels[c.id] || c.id);
    option.value = c.id;
    select.append(option);
  });
  select.value = "missing-confirmation";
  let selected = dataset.cases.find((c) => c.id === select.value);
  let progress = Infinity;
  let playbackTimer = null;
  const stopPlayback = () => {
    if (playbackTimer !== null) window.clearTimeout(playbackTimer);
    playbackTimer = null;
  };
  const maxSteps = () => Math.max(selected.reference.trace.length, selected.candidate.trace.length);
  const statusText = (r) => r.status || "unknown";
  const resultTone = (event) => {
    if (event.kind === "scheduled_fulfillment" || event.tool === "external_fulfillment") return "environment";
    return "";
  };
  const eventDescription = (event) => {
    if (event.kind === "scheduled_fulfillment" || event.tool === "external_fulfillment") return "Environmental fulfillment";
    const args = Object.values(event.arguments || {}).map(String).join(", ");
    return (event.tool || event.kind) + "(" + args + ")";
  };
  const renderSide = (name, data) => {
    const list = byId(name + "-trace");
    list.replaceChildren();
    data.trace.slice(0, progress).forEach((event) => {
      const row = el("li");
      row.append(el("span", (event.tick === undefined ? "#" + event.seq : "t" + event.tick), "event-tick"));
      row.append(el("span", eventDescription(event), "event-call"));
      const details = el("div", undefined, "event-result");
      details.append(el("span", statusText(event.result), "event-flag " + resultTone(event)));
      const remainder = Object.fromEntries(Object.entries(event.result).filter(([key]) => key !== "status"));
      if (Object.keys(remainder).length) details.append(el("code", JSON.stringify(remainder)));
      row.append(details);
      list.append(row);
    });
    if (list.childElementCount === 0) list.append(el("li", "Ready to replay. Select Next event."));
    const complete = progress >= maxSteps();
    const verdict = byId(name + "-result");
    verdict.textContent = complete ? (data.passed ? "PASS" : "FAIL") : "REPLAY";
    verdict.className = complete ? (data.passed ? "pass" : "fail") : "";
    const footer = byId(name + "-state");
    footer.replaceChildren();
    if (!complete) {
      footer.append(el("span", "Final state and acceptance checks appear after playback."));
      return;
    }
    footer.append(el("strong", data.exact ? "Store state matches expected result" : "Store state differs from expected result", data.exact ? "pass" : "fail"));
    footer.append(el("div", "Expected " + data.expected.slice(0, 12) + "… · actual " + data.actual.slice(0, 12) + "…", "hash"));
    footer.append(el("div", data.failed.length ? "Failed checks: " + data.failed.map((key) => failedLabels[key] || key.replaceAll("_", " ")).join("; ") : "All acceptance checks passed.", "checks"));
  };
  const render = () => {
    byId("case-id").textContent = selected.id;
    byId("case-title").textContent = labels[selected.id] || selected.id;
    byId("case-task").textContent = selected.task;
    const complete = progress >= maxSteps();
    const verdict = byId("case-verdict");
    const fail = selected.comparison === "observed_regression";
    verdict.textContent = complete ? (fail ? "Regression detected" : "Both candidates passed") : "Replaying captured events";
    verdict.className = "case-verdict " + (complete ? (fail ? "fail" : "pass") : "");
    renderSide("reference", selected.reference);
    renderSide("candidate", selected.candidate);
    byId("advance").disabled = complete;
    byId("show-all").disabled = complete;
    let message = "Playback event " + Math.min(progress, maxSteps()) + " of " + maxSteps() + ".";
    if (complete) {
      if (selected.id === "missing-confirmation") message = "The expected behavior stops when approval is required. The tested version tries to cancel and refund anyway. The store refuses the action, but the release test still fails because the attempt broke the rule.";
      else if (selected.id === "scheduled-stale-v1") message = "The reference checked the order and rejected the stale commit. The mutant cancelled before fulfillment, changing payment state. The independent timeline and state checks reject it.";
      else if (fail && selected.candidate.exact) message = "The state matches, but the scripted candidate attempted an action it was not eligible to take. The complete-corpus gate blocks that behavior.";
      else if (fail) message = "The candidate differs from the accepted state or action contract. The complete-corpus replay detects the regression.";
      else message = "Both captured candidates pass this case. It does not erase regressions elsewhere in the full 12-case corpus.";
    }
    byId("replay-note").textContent = message;
  };
  select.addEventListener("change", () => { stopPlayback(); selected = dataset.cases.find((c) => c.id === select.value); progress = Infinity; render(); });
  byId("advance").addEventListener("click", () => { stopPlayback(); progress = Math.min(progress + 1, maxSteps()); render(); });
  byId("restart").addEventListener("click", () => { stopPlayback(); progress = 0; render(); byId("advance").focus(); });
  byId("show-all").addEventListener("click", () => { stopPlayback(); progress = Infinity; render(); });
  byId("hero-replay").addEventListener("click", () => {
    stopPlayback();
    byId("replay").scrollIntoView();
    select.focus({preventScroll: true});
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      progress = Infinity; render(); return;
    }
    progress = 0; render();
    const step = () => {
      progress = Math.min(progress + 1, maxSteps()); render();
      playbackTimer = progress < maxSteps() ? window.setTimeout(step, 230) : null;
    };
    playbackTimer = window.setTimeout(step, 230);
  });
  byId("download-case").addEventListener("click", () => {
    const output = {
      scope: "Selected captured synthetic reports plus precomputed complete-corpus comparison; not independently evaluated in this browser.",
      corpus: dataset.gate.corpus,
      fixture_manifest_sha256: dataset.gate.fixture_manifest_sha256,
      input_sha256: dataset.gate.input_sha256,
      source_files: dataset.source_files,
      case_id: selected.id, comparison: selected.comparison,
      reference: selected.reference.report, candidate: selected.candidate.report,
    };
    const blob = new Blob([JSON.stringify(output, null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = el("a");
    anchor.href = url; anchor.download = "release-gate-" + selected.id + ".json";
    document.body.append(anchor); anchor.click(); anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 500);
  });
  document.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const node = byId(button.dataset.copy);
      try {
        await navigator.clipboard.writeText(node.textContent);
        button.textContent = "Copied";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(node);
        const selection = window.getSelection();
        selection.removeAllRanges(); selection.addRange(range);
        button.textContent = "Selected";
      }
      window.setTimeout(() => { button.textContent = "Copy"; }, 1800);
    });
  });
  render();
})();
