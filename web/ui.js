// SPDX-License-Identifier: GPL-3.0-or-later
const $ = (id) => document.getElementById(id);
let lastHistory = "";
export async function api(path, body, form = false) {
  const options =
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "X-P2-Client": "local" },
          body: form ? body : JSON.stringify(body),
        };
  if (body !== undefined && !form)
    options.headers["Content-Type"] = "application/json";
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok)
    throw new Error(
      typeof result.detail === "string"
        ? result.detail
        : "Invalid input; check the values and retry",
    );
  return result;
}
export function historyRows(history) {
  const key = JSON.stringify(history);
  if (key === lastHistory) return;
  lastHistory = key;
  $("history").replaceChildren();
  if (!history.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No print history yet.";
    $("history").append(p);
  }
  const labels = {
    done: "Finished",
    sent: "Sent",
    failed: "Failed",
    cancelled: "Stopped",
    interrupted: "Interrupted",
    running: "Running",
    queued: "Connecting",
  };
  for (const job of history.slice(0, 5)) {
    const row = document.createElement("div");
    row.className = "history-row";
    const text = document.createElement("div"),
      title = document.createElement("div");
    title.className = "history-title";
    if (job.kind === "print") {
      const link = document.createElement("a");
      link.href = `/api/jobs/${job.id}/preview`;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = job.title;
      title.append(link);
    } else title.textContent = job.title;
    const sub = document.createElement("div");
    sub.className = "history-sub";
    sub.textContent = `${(job.model || "p2").toUpperCase()} · ${new Date(job.created_at).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit" })}　${job.message}`;
    text.append(title, sub);
    const tag = document.createElement("span");
    tag.className = `history-tag ${job.state}`;
    tag.textContent = labels[job.state] || job.state;
    row.append(text, tag);
    $("history").append(row);
  }
}
