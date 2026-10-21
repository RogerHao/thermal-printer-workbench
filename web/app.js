// SPDX-License-Identifier: GPL-3.0-or-later
import { api, historyRows } from "./ui.js";
const $ = (id) => document.getElementById(id);
let mode = "text",
  selectedFile = null,
  preview = null,
  dirty = true;
let refreshTicket = 0;
let generation = 0,
  debounce = null,
  state = null,
  submitting = false;
let lastJob = null,
  scanning = false,
  serviceOffline = false;
const controls = [
  "size",
  "font",
  "align",
  "image-mode",
  "image-scale",
  "contrast",
  "threshold",
  "rotate",
  "enhance",
];

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
  $("notice").classList.toggle("error", error);
}
function canPrint() {
  return (
    preview &&
    preview.model === state?.model &&
    !dirty &&
    !submitting &&
    !scanning &&
    !state?.active &&
    state?.target?.address
  );
}
function buttons() {
  $("print").disabled = !canPrint();
  $("check").disabled =
    submitting || scanning || !!state?.active || !state?.target?.address;
  $("feed").disabled = $("check").disabled;
  $("scan").disabled = submitting || scanning || !!state?.active;
  $("printer-model").disabled =
    submitting || scanning || !!state?.active || !state;
  for (const button of $("device-results").querySelectorAll("button"))
    button.disabled = submitting || scanning || !!state?.active;
  $("cancel").hidden =
    !state?.active || !["print", "feed"].includes(state.active.kind);
}
function saveDraft() {
  localStorage.setItem(
    "p2-draft",
    JSON.stringify({
      text: $("text").value,
      size: $("size").value,
      font: $("font").value,
      align: $("align").value,
    }),
  );
}
function changed() {
  dirty = true;
  generation += 1;
  $("count").textContent = `${$("text").value.length} characters`;
  $("contrast-label").value = $("contrast").value;
  $("threshold-label").value = $("threshold").value;
  $("threshold-control").hidden = $("image-mode").value !== "threshold";
  $("enhance-control").hidden =
    state?.model !== "l2" ||
    (mode === "image" && $("image-mode").value !== "threshold");
  buttons();
  saveDraft();
  clearTimeout(debounce);
  debounce = setTimeout(updatePreview, 550);
}
async function updatePreview() {
  clearTimeout(debounce);
  const ticket = ++generation;
  if (
    (mode === "text" && !$("text").value.trim()) ||
    (mode === "image" && !selectedFile)
  ) {
    preview = null;
    dirty = true;
    $("preview").hidden = true;
    $("empty-preview").hidden = false;
    $("download").hidden = true;
    $("paper").classList.remove("loading");
    buttons();
    return;
  }
  $("paper").classList.add("loading");
  try {
    let result;
    if (mode === "text") {
      result = await api("/api/preview/text", {
        model: state?.model || "p2",
        enhance: $("enhance").value === "light",
        text: $("text").value,
        size: Number($("size").value),
        font: $("font").value,
        align: $("align").value,
      });
    } else {
      const form = new FormData();
      form.append("file", selectedFile);
      form.append(
        "options",
        JSON.stringify({
          model: state?.model || "p2",
          enhance: $("enhance").value === "light",
          mode: $("image-mode").value,
          scale: $("image-scale").value,
          contrast: Number($("contrast").value),
          threshold: Number($("threshold").value),
          rotate: Number($("rotate").value),
        }),
      );
      result = await api("/api/preview/image", form, true);
    }
    if (ticket !== generation) return;
    // Load the new image before enabling print, so the displayed pixels match the job.
    const loaded = new Image();
    loaded.src = result.url;
    await loaded.decode();
    if (ticket !== generation) return;
    preview = result;
    dirty = false;
    $("preview").src = result.url;
    $("preview").hidden = false;
    $("empty-preview").hidden = true;
    $("download").href = result.url;
    $("download").hidden = false;
    $("download").download = `${result.model}-preview.png`;
    $("preview-meta").textContent =
      `${result.width} × ${result.height} dots · ${result.enhancement === "light" ? "Light enhancement" : "Original monochrome"}`;
    if (!state?.active)
      $("job-message").textContent =
        "Preview and print use the same monochrome image.";
    notice();
  } catch (error) {
    if (ticket === generation) {
      dirty = true;
      notice(error.message, true);
    }
  } finally {
    if (ticket === generation) {
      $("paper").classList.remove("loading");
      buttons();
    }
  }
}
function setMode(next) {
  mode = next;
  for (const item of ["text", "image"]) {
    $(`${item}-tab`).setAttribute("aria-selected", String(item === mode));
    $(`${item}-tab`).tabIndex = item === mode ? 0 : -1;
    $(`${item}-panel`).hidden = item !== mode;
  }
  changed();
}
function fileSelected(file) {
  if (!file) return;
  if (file.size > 20 * 1024 * 1024) {
    notice("Images must not exceed 20 MB", true);
    return;
  }
  selectedFile = file;
  $("file-label").textContent = file.name;
  changed();
}
async function refreshState() {
  const ticket = ++refreshTicket;
  try {
    const next = await api("/api/state");
    if (ticket !== refreshTicket) return;
    const switched =
      !state ||
      state.model !== next.model ||
      state.target.address !== next.target.address;
    state = next;
    $("printer-model").value = state.model;
    if (switched) {
      preview = null;
      $("preview").hidden = true;
      $("empty-preview").hidden = false;
      $("download").hidden = true;
      const profile = state.profiles[state.model];
      $("density").value = profile.density;
      $("enhance").value = profile.enhance ? "light" : "none";
      $("native-option").textContent =
        `Native pixels (up to ${profile.width} wide)`;
      $("preview-meta").textContent =
        `${profile.label} · ${profile.width} dots wide`;
      changed();
    }
    if (serviceOffline) notice();
    serviceOffline = false;
    const d = state.device;
    $("device-name").textContent =
      state.target.name || `${state.model.toUpperCase()} not selected`;
    $("target-description").textContent = state.target.address
      ? `${state.target.name} · ${state.target.address}`
      : "No printer selected";
    const checked = d.checked_at
      ? new Date(d.checked_at).toLocaleTimeString("en", {
          hour: "2-digit",
          minute: "2-digit",
        })
      : "";
    $("device-status").textContent = state.active
      ? "Processing a job"
      : d.available
        ? `${d.battery ?? "—"}% battery · checked ${checked}`
        : d.message
          ? "Check connection"
          : "Not checked";
    $("device-dot").className =
      `dot ${d.available ? "ready" : d.message ? "failed" : ""}`;
    if (state.active) {
      $("job-message").textContent = state.active.message;
      $("progress").hidden = false;
      $("progress").value = state.active.progress;
    } else {
      $("progress").hidden = true;
      const latest = state.history[0];
      if (latest && lastJob !== `${latest.id}:${latest.state}`) {
        $("job-message").textContent = latest.message;
        if (["failed", "interrupted"].includes(latest.state))
          notice(latest.message, true);
        lastJob = `${latest.id}:${latest.state}`;
      }
    }
    historyRows(state.history);
    buttons();
  } catch {
    if (ticket !== refreshTicket) return;
    serviceOffline = true;
    state = null;
    buttons();
    $("device-status").textContent = "Local service offline";
    notice(
      "Local service is offline. Run scripts/printer-web again to reconnect.",
      true,
    );
  }
}
async function action(kind) {
  if (submitting || state?.active) return;
  if (kind === "print" && !canPrint()) return;
  submitting = true;
  buttons();
  notice();
  try {
    const body = {
      request_id: crypto.randomUUID(),
      kind,
      model: state.model,
      address: state.target.address,
      density: Number($("density").value),
    };
    if (kind === "print") body.preview_id = preview.id;
    const job = await api("/api/jobs", body);
    $("job-message").textContent = job.message;
    await refreshState();
  } catch (error) {
    notice(error.message, true);
  } finally {
    submitting = false;
    buttons();
  }
}
async function scan() {
  scanning = true;
  buttons();
  $("scan").textContent = "Scanning...";
  notice("Scanning for P2 and L2; allow about 40 seconds.");
  $("device-results").replaceChildren();
  try {
    const result = await api("/api/scan", {});
    if (!result.devices.length) {
      notice(
        "No P2 or L2 found. Turn the printer on, move it closer and scan again.",
        true,
      );
      return;
    }
    for (const target of result.devices) {
      const button = document.createElement("button");
      button.className = "secondary";
      button.textContent = `Use ${target.name} (${target.address.slice(-5)})`;
      button.onclick = async () => {
        try {
          submitting = true;
          buttons();
          await api("/api/device", target);
          await refreshState();
          submitting = false;
          await action("check");
        } catch (error) {
          notice(error.message, true);
        } finally {
          submitting = false;
          buttons();
        }
      };
      $("device-results").append(button);
    }
    notice("Select a printer to check its connection.");
  } catch (error) {
    notice(error.message, true);
  } finally {
    scanning = false;
    $("scan").textContent = "Scan for printers";
    buttons();
  }
}
$("printer-model").onchange = async () => {
  submitting = true;
  refreshTicket += 1;
  generation += 1;
  dirty = true;
  buttons();
  try {
    await api("/api/selection", { model: $("printer-model").value });
    await refreshState();
    notice();
  } catch (error) {
    notice(error.message, true);
    await refreshState();
  } finally {
    submitting = false;
    changed();
  }
};
$("text-tab").onclick = () => setMode("text");
$("image-tab").onclick = () => setMode("image");
for (const item of ["text", "image"])
  $(`${item}-tab`).onkeydown = (event) => {
    if (["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      const next = mode === "text" ? "image" : "text";
      setMode(next);
      $(`${next}-tab`).focus();
    }
  };
$("text").oninput = changed;
for (const id of controls) $(id).oninput = changed;
$("refresh").onclick = updatePreview;
$("file").onchange = () => fileSelected($("file").files[0]);
for (const event of ["dragenter", "dragover"])
  $("dropzone").addEventListener(event, (e) => {
    e.preventDefault();
    $("dropzone").classList.add("drag");
  });
for (const event of ["dragleave", "drop"])
  $("dropzone").addEventListener(event, (e) => {
    e.preventDefault();
    $("dropzone").classList.remove("drag");
  });
$("dropzone").addEventListener("drop", (e) =>
  fileSelected(e.dataTransfer.files[0]),
);
$("print").onclick = () => action("print");
$("check").onclick = () => action("check");
$("feed").onclick = () => action("feed");
$("scan").onclick = scan;
$("cancel").onclick = async () => {
  try {
    await api("/api/cancel", {});
    await refreshState();
  } catch (error) {
    notice(error.message, true);
  }
};
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
    event.preventDefault();
    updatePreview();
  }
});
try {
  const draft = JSON.parse(localStorage.getItem("p2-draft"));
  if (draft)
    for (const key of ["text", "size", "font", "align"])
      if (draft[key]) $(key).value = draft[key];
} catch {
  /* Ignore old local drafts. */
}
await refreshState();
changed();
setInterval(refreshState, 1500);
