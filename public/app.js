(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const editor = $("#sourceEditor");
  const fileInput = $("#fileInput");
  const dropZone = $("#dropZone");
  const runButton = $("#runButton");
  const outputCode = $("#outputCode");
  const outputPre = $("#outputPre");
  const emptyState = $("#emptyState");
  const activityList = $("#activityList");
  const toast = $("#toast");
  const accessGate = $("#accessGate");
  const appShell = $("#appShell");
  const accessForm = $("#accessForm");
  const accessKeyInput = $("#accessKeyInput");
  const accessMessage = $("#accessMessage");

  const MAX_SOURCE_BYTES = 2 * 1024 * 1024;
  const STORAGE_KEY = "obsidian_access_key";
  let accessKey = sessionStorage.getItem(STORAGE_KEY) || "";
  let toastTimer = 0;
  let outputText = "";
  let accessRequired = false;

  function showToast(message) {
    toast.textContent = String(message || "Something went wrong.");
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 2600);
  }

  function addLog(message, type = "") {
    const placeholder = activityList.querySelector(".activity-empty");
    if (placeholder) placeholder.remove();

    const row = document.createElement("div");
    row.className = "log-row" + (type ? " " + type : "");
    const time = document.createElement("span");
    time.className = "log-time";
    time.textContent = new Date().toLocaleTimeString([], {
      hour: "2-digit", minute: "2-digit", second: "2-digit"
    });
    const mark = document.createElement("span");
    mark.className = "log-mark";
    mark.textContent = type === "fail" ? "×" : type === "warn" ? "!" : "›";
    const detail = document.createElement("span");
    detail.textContent = String(message);
    row.append(time, mark, detail);
    activityList.prepend(row);

    const rows = activityList.querySelectorAll(".log-row");
    if (rows.length > 30) rows[rows.length - 1].remove();
    $("#activityCount").textContent = activityList.querySelectorAll(".log-row").length + " EVENTS";
  }

  function setStatus(label, state = "") {
    const target = $("#resultStatus");
    target.className = "result-status" + (state ? " " + state : "");
    target.replaceChildren();
    const dot = document.createElement("i");
    const text = document.createElement("span");
    text.textContent = label;
    target.append(dot, text);
  }

  function showGate(message = "") {
    appShell.hidden = true;
    accessGate.hidden = false;
    accessMessage.textContent = message || "Your key is checked by the server and is never included in the page source.";
    accessMessage.classList.toggle("error", Boolean(message));
    accessKeyInput.value = "";
    window.setTimeout(() => accessKeyInput.focus(), 40);
  }

  function showWorkspace() {
    accessGate.hidden = true;
    appShell.hidden = false;
  }

  function lockWorkspace(message = "Access key required.") {
    accessKey = "";
    sessionStorage.removeItem(STORAGE_KEY);
    showGate(message);
  }

  async function fetchApi(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (accessKey) headers.set("x-access-key", accessKey);
    const response = await fetch(path, {
      ...options,
      headers,
      cache: "no-store"
    });
    if (response.status === 401 && accessRequired) {
      lockWorkspace("That key was rejected. Enter the correct project access key.");
    }
    return response;
  }

  function renderEngines(data) {
    const select = $("#engineSelect");
    const engines = Array.isArray(data.engines) ? data.engines : [];
    select.replaceChildren();

    const groups = [
      ["available", "ACTIVE ENGINES"],
      ["experimental", "EXPERIMENTAL"],
      ["unavailable", "NOT DEPLOYED"]
    ];
    for (const [status, label] of groups) {
      const matching = engines.filter((item) => item.status === status);
      if (!matching.length) continue;
      const group = document.createElement("optgroup");
      group.label = label;
      for (const item of matching) {
        const option = document.createElement("option");
        option.value = item.id;
        option.textContent = item.label;
        option.disabled = status === "unavailable";
        group.append(option);
      }
      select.append(group);
    }
    if (!select.options.length) {
      const option = document.createElement("option");
      option.value = "auto";
      option.textContent = "Auto detect";
      select.append(option);
    }

    $("#engineCount").textContent = Number(data.activeCount || 0).toString().padStart(2, "0");
    $("#engineStatus").innerHTML = "<i></i> ENGINES ONLINE";
  }

  async function getEngines(key = accessKey) {
    const headers = {};
    if (key) headers["x-access-key"] = key;
    const response = await fetch("/api/engines", {headers, cache: "no-store"});
    const data = await response.json().catch(() => ({}));
    return {response, data};
  }

  async function initialize() {
    try {
      const healthResponse = await fetch("/api/health", {cache: "no-store"});
      if (!healthResponse.ok) throw new Error("The API health check failed.");
      const health = await healthResponse.json();
      accessRequired = Boolean(health.accessKeyRequired);

      if (accessRequired) {
        if (!accessKey) {
          showGate();
          return;
        }
        const checked = await getEngines(accessKey);
        if (!checked.response.ok) {
          lockWorkspace("Saved access key is no longer valid. Enter it again.");
          return;
        }
        showWorkspace();
        renderEngines(checked.data);
      } else {
        accessKey = "";
        sessionStorage.removeItem(STORAGE_KEY);
        const checked = await getEngines("");
        if (!checked.response.ok) throw new Error(checked.data.details || checked.data.error || "Could not load engines.");
        showWorkspace();
        renderEngines(checked.data);
      }
      addLog("Obsidian workspace initialized", "ok");
    } catch (error) {
      $("#engineStatus").textContent = "API UNAVAILABLE";
      showToast(error.message || "Could not connect to the analysis API.");
      showGate("The API could not be reached. Refresh the page and try again.");
    }
  }

  accessForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const candidate = accessKeyInput.value.trim();
    if (!candidate) {
      accessMessage.textContent = "Enter the project access key.";
      accessMessage.classList.add("error");
      return;
    }
    const button = $("#unlockButton");
    button.disabled = true;
    button.textContent = "Checking…";
    try {
      const checked = await getEngines(candidate);
      if (!checked.response.ok) {
        accessKey = "";
        accessMessage.textContent = checked.data.details || "The access key was rejected.";
        accessMessage.classList.add("error");
        accessKeyInput.select();
        return;
      }
      accessKey = candidate;
      sessionStorage.setItem(STORAGE_KEY, candidate);
      showWorkspace();
      renderEngines(checked.data);
      addLog("Private session verified", "ok");
    } catch (error) {
      accessMessage.textContent = "Could not verify the key. Check your connection and try again.";
      accessMessage.classList.add("error");
    } finally {
      button.disabled = false;
      button.innerHTML = 'Unlock <span>↗</span>';
    }
  });

  function updateSourceStats() {
    const value = editor.value;
    const lines = value ? value.split("\n").length : 0;
    $("#sourceStats").textContent = value.length.toLocaleString() + " characters · " + lines.toLocaleString() + " lines";

    const count = Math.max(1, lines);
    const visible = Math.min(count, 4000);
    const numbers = [];
    for (let i = 1; i <= visible; i++) numbers.push(i);
    if (count > visible) numbers.push("…");
    $("#lineNumbers").textContent = numbers.join("\n");
    $("#lineNumbers").scrollTop = editor.scrollTop;
  }

  function clearOutput() {
    outputText = "";
    outputCode.textContent = "";
    outputPre.hidden = true;
    emptyState.hidden = false;
    $("#copyButton").disabled = true;
    $("#downloadButton").disabled = true;
    $("#outputStats").textContent = "—";
    $("#outputWarning").hidden = true;
    $("#outputWarning").textContent = "";
    setStatus("WAITING FOR INPUT");
  }

  function setOutput(text, metadata) {
    outputText = String(text || "");
    outputCode.textContent = outputText;
    outputPre.hidden = false;
    emptyState.hidden = true;
    $("#copyButton").disabled = !outputText;
    $("#downloadButton").disabled = !outputText;
    $("#outputStats").textContent = metadata || outputText.length.toLocaleString() + " CHARACTERS";
  }

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  async function loadFile(file) {
    if (!file) return;
    const name = file.name || "script.lua";
    if (!/\.(lua|luau|txt)$/i.test(name)) {
      showToast("Choose a .lua, .luau, or .txt file.");
      return;
    }
    if (file.size > MAX_SOURCE_BYTES) {
      showToast("File is too large. Maximum file size is 2 MB.");
      return;
    }
    try {
      const value = await file.text();
      if (new TextEncoder().encode(value).byteLength > MAX_SOURCE_BYTES) {
        showToast("File exceeds the 2 MB file-size limit.");
        return;
      }
      editor.value = value;
      $("#fileName").textContent = name;
      $("#fileSize").textContent = formatSize(file.size);
      $("#fileRow").hidden = false;
      updateSourceStats();
      clearOutput();
      addLog("Loaded " + name, "ok");
    } catch {
      showToast("Could not read that file.");
    }
  }

  $("#browseButton").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files[0]) loadFile(fileInput.files[0]);
    fileInput.value = "";
  });
  $("#removeFile").addEventListener("click", () => {
    $("#fileRow").hidden = true;
    editor.value = "";
    updateSourceStats();
    clearOutput();
  });

  editor.addEventListener("input", () => {
    $("#fileRow").hidden = true;
    updateSourceStats();
  });
  editor.addEventListener("scroll", () => {
    $("#lineNumbers").scrollTop = editor.scrollTop;
  });
  editor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      runDeobfuscation();
    }
    if (event.key === "Tab") {
      event.preventDefault();
      const start = editor.selectionStart;
      const end = editor.selectionEnd;
      editor.setRangeText("  ", start, end, "end");
      updateSourceStats();
    }
  });

  ["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
  }));
  dropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) loadFile(file);
  });

  $("#pasteButton").addEventListener("click", async () => {
    try {
      const value = await navigator.clipboard.readText();
      if (!value) return showToast("Clipboard is empty.");
      editor.value = value;
      $("#fileRow").hidden = true;
      updateSourceStats();
      clearOutput();
      addLog("Pasted source from clipboard", "ok");
    } catch {
      showToast("Clipboard access was blocked by the browser.");
    }
  });

  $("#clearButton").addEventListener("click", () => {
    editor.value = "";
    $("#fileRow").hidden = true;
    updateSourceStats();
    clearOutput();
    addLog("Source editor cleared", "warn");
  });

  async function runDeobfuscation() {
    const code = editor.value;
    const version = $("#engineSelect").value;
    const gameId = $("#gameIdInput").value.trim();
    const placeId = $("#placeIdInput").value.trim();
    if (gameId && !/^\\d+$/.test(gameId)) {
      showToast("Universe ID must contain digits only.");
      return;
    }
    if (placeId && !/^\\d+$/.test(placeId)) {
      showToast("Place ID must contain digits only.");
      return;
    }
    if (placeId && !gameId) {
      showToast("Enter the Universe ID together with the Place ID.");
      return;
    }
    if (!code.trim()) {
      showToast("Paste or upload a script first.");
      editor.focus();
      return;
    }
    if (new TextEncoder().encode(code).byteLength > MAX_SOURCE_BYTES) {
      showToast("Source exceeds the 2 MB file-size limit.");
      return;
    }

    runButton.disabled = true;
    runButton.querySelector(".run-label").textContent = "Analyzing source…";
    setStatus("ANALYZING SOURCE", "busy");
    clearOutput();
    setStatus("ANALYZING SOURCE", "busy");
    addLog("Source submitted to the selected engine", "ok");

    try {
      const response = await fetchApi("/api/deobfuscate", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({code, version, gameId: gameId || null, placeId: placeId || null})
      });
      const data = await response.json().catch(() => ({}));
      if (response.status === 401) throw new Error("Access key required.");
      if (!response.ok || !data.ok) {
        throw new Error(data.details || data.error || "The engine could not process this source.");
      }
      const output = typeof data.output === "string" ? data.output : "";
      if (!output.trim()) throw new Error("The engine returned an empty result.");

      const lineCount = Number(data.outputLines || (output.split("\n").length));
      setOutput(output, Number(data.outputCharacters || output.length).toLocaleString() + " CHARACTERS · " + lineCount.toLocaleString() + " LINES");
      addLog("Engine: " + (data.detectedEngine || "Auto detect"), "ok");

      if (data.outputMode === "partial_trace" || data.outputMode === "partial_devirt") {
        const traceOnly = data.outputMode === "partial_trace";
        const warning = data.warning || "The engine returned incomplete output.";
        setStatus(traceOnly ? "PARTIAL TRACE · VM NOT LIFTED" : "PARTIAL LIFT · CONSTANTS MISSING", "error");
        $("#outputWarning").textContent = warning + " Review the output; it is not a complete reconstruction.";
        $("#outputWarning").hidden = false;
        addLog(warning, "warn");
        if (!traceOnly && data.unresolvedConstants) {
          addLog(Number(data.unresolvedConstants).toLocaleString() + " unresolved constant placeholders remain.", "warn");
        }
        showToast(traceOnly ? "Partial trace only. VM reconstruction did not complete." : "Partial lift. Some constants remain undecoded.");
      } else if (data.outputMode === "experimental") {
        setStatus("EXPERIMENTAL OUTPUT · REVIEW", "error");
        $("#outputWarning").textContent = data.warning || "This engine is experimental. Review the output for remaining obfuscation."; 
        $("#outputWarning").hidden = false;
        addLog("Experimental engine result returned; review the output carefully.", "warn");
        showToast("Experimental output ready. Review before relying on it.");
      } else {
        setStatus("RECONSTRUCTED OUTPUT READY", "done");
        addLog("Reconstructed " + lineCount.toLocaleString() + " lines of source", "ok");
        showToast("Deobfuscation finished.");
      }
    } catch (error) {
      setStatus("PROCESSING FAILED", "error");
      addLog(error.message || "Request failed", "fail");
      showToast((error.message || "Processing failed").slice(0, 150));
    } finally {
      runButton.disabled = false;
      runButton.querySelector(".run-label").textContent = "Deobfuscate script";
    }
  }

  runButton.addEventListener("click", runDeobfuscation);

  $("#copyButton").addEventListener("click", async () => {
    if (!outputText) return;
    try {
      await navigator.clipboard.writeText(outputText);
      showToast("Output copied.");
      addLog("Output copied to clipboard", "ok");
    } catch {
      const temporary = document.createElement("textarea");
      temporary.value = outputText;
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      document.body.append(temporary);
      temporary.select();
      const copied = document.execCommand("copy");
      temporary.remove();
      showToast(copied ? "Output copied." : "Clipboard access was blocked.");
    }
  });

  $("#downloadButton").addEventListener("click", () => {
    if (!outputText) return;
    const blob = new Blob([outputText], {type: "text/plain;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "script.deobfuscated.lua";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    addLog("Downloaded reconstructed source", "ok");
  });

  updateSourceStats();
  initialize();
})();