(() => {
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
  let outputText = "";
  let toastTimer = null;

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 2200);
  }

  function addLog(message, type) {
    const empty = activityList.querySelector(".activity-empty");
    if (empty) empty.remove();
    const row = document.createElement("div");
    row.className = "log-row" + (type ? " " + type : "");
    const time = document.createElement("span");
    time.className = "log-time";
    time.textContent = new Date().toLocaleTimeString([], {hour:"2-digit", minute:"2-digit", second:"2-digit"});
    const mark = document.createElement("span");
    mark.className = "log-mark";
    mark.textContent = type === "fail" ? "×" : (type === "warn" ? "!" : "›");
    const text = document.createElement("span");
    text.textContent = message;
    row.append(time, mark, text);
    activityList.prepend(row);
    $("#activityCount").textContent = activityList.querySelectorAll(".log-row").length + " EVENTS";
  }

  function updateSourceStats() {
    const text = editor.value;
    const lines = text ? text.split("\n").length : 0;
    $("#sourceStats").textContent = text.length.toLocaleString() + " characters · " + lines.toLocaleString() + " lines";
    const shown = Math.max(1, lines || 1);
    $("#lineNumbers").textContent = Array.from({length:shown}, (_, i) => i + 1).join("\n");
    $("#lineNumbers").scrollTop = editor.scrollTop;
  }

  function setStatus(label, state) {
    const el = $("#resultStatus");
    el.className = "result-status" + (state ? " " + state : "");
    el.innerHTML = "<i></i>" + label;
  }

  function setOutput(text, metadata) {
    outputText = text;
    outputCode.textContent = text;
    outputPre.hidden = false;
    emptyState.hidden = true;
    $("#copyButton").disabled = false;
    $("#downloadButton").disabled = false;
    $("#outputStats").textContent = metadata || text.length.toLocaleString() + " CHARACTERS";
  }

  function clearOutput() {
    outputText = "";
    outputCode.textContent = "";
    outputPre.hidden = true;
    emptyState.hidden = false;
    $("#copyButton").disabled = true;
    $("#downloadButton").disabled = true;
    $("#outputStats").textContent = "—";
    setStatus("WAITING FOR INPUT", "");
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
    if (file.size > 1_200_000) {
      showToast("File is too large. Maximum is 800,000 characters.");
      return;
    }
    try {
      const text = await file.text();
      editor.value = text;
      $("#fileName").textContent = name;
      $("#fileSize").textContent = formatSize(file.size);
      $("#fileRow").hidden = false;
      updateSourceStats();
      clearOutput();
      addLog("Loaded " + name, "ok");
    } catch (error) {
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
  editor.addEventListener("input", updateSourceStats);
  editor.addEventListener("scroll", () => { $("#lineNumbers").scrollTop = editor.scrollTop; });
  editor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") runDeobfuscation();
    if (event.key === "Tab") {
      event.preventDefault();
      const start = editor.selectionStart;
      const end = editor.selectionEnd;
      editor.setRangeText("  ", start, end, "end");
      updateSourceStats();
    }
  });

  ["dragenter", "dragover"].forEach(name => dropZone.addEventListener(name, event => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach(name => dropZone.addEventListener(name, event => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
  }));
  dropZone.addEventListener("drop", event => {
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
    } catch (error) {
      showToast("Clipboard access was blocked by your browser.");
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
    if (!code.trim()) {
      showToast("Paste or upload a script first.");
      editor.focus();
      return;
    }
    if (code.length > 800000) {
      showToast("Source exceeds the 800,000 character limit.");
      return;
    }

    runButton.disabled = true;
    runButton.querySelector(".run-label").textContent = "Processing source...";
    setStatus("ANALYZING SOURCE", "");
    clearOutput();
    addLog("Request sent to static analysis engine", "ok");
    addLog("Detecting wrapper and selected engine", "ok");

    try {
      const response = await fetch("/api/deobfuscate", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({code, version})
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) {
        const message = data.details || data.error || "The engine could not process this source.";
        throw new Error(message);
      }
      setOutput(data.output, data.outputCharacters.toLocaleString() + " CHARACTERS · " + data.outputLines.toLocaleString() + " LINES");
      addLog("Engine: " + data.detectedEngine, "ok");
      if (data.outputMode === "partial_trace" || data.outputMode === "partial_devirt") {
        const traceOnly = data.outputMode === "partial_trace";
        setStatus(traceOnly ? "PARTIAL TRACE · VM NOT LIFTED" : "PARTIAL LIFT · CONSTANTS MISSING", "error");
        addLog(data.warning || "The engine returned incomplete output.", "warn");
        if (!traceOnly && data.unresolvedConstants) {
          addLog(data.unresolvedConstants.toLocaleString() + " unresolved constant placeholders remain.", "warn");
        }
        addLog("Output contains " + data.outputLines.toLocaleString() + " lines; reconstruction is incomplete.", "warn");
        showToast(traceOnly ? "Partial trace only — VM reconstruction did not complete." : "Partial lift — some constants remain undecoded.");
      } else {
        setStatus("RECONSTRUCTED OUTPUT READY", "done");
        addLog("Reconstructed " + data.outputLines.toLocaleString() + " lines of source", "ok");
        showToast("Deobfuscation finished.");
      }
    } catch (error) {
      setStatus("PROCESSING FAILED", "error");
      addLog(error.message || "Request failed", "fail");
      showToast((error.message || "Processing failed").slice(0, 120));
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
    } catch (error) {
      const range = document.createRange();
      range.selectNodeContents(outputCode);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      showToast("Select the highlighted output and copy it.");
    }
  });

  $("#downloadButton").addEventListener("click", () => {
    if (!outputText) return;
    const blob = new Blob([outputText], {type:"text/plain;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "script.deobfuscated.lua";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    addLog("Downloaded reconstructed source", "ok");
  });

  updateSourceStats();
  addLog("Obsidian workspace initialized", "ok");
})();