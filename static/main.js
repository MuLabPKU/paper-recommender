// --- Daily digest toggle ---

function toggleDigest() {
  const body = document.getElementById("digest-body");
  const toggle = document.getElementById("digest-toggle");
  if (!body) return;
  const collapsed = body.classList.toggle("digest-collapsed");
  if (toggle) toggle.textContent = collapsed ? "▸ expand" : "▾ collapse";
}

// --- Rating panel ---

function toggleRating(arxivId) {
  const panel = document.getElementById("rating-" + arxivId);
  if (!panel) return;
  panel.style.display = panel.style.display === "none" ? "block" : "none";
}

function setStar(starEl) {
  const val = parseInt(starEl.dataset.val);
  const dim = starEl.dataset.dim;
  const id  = starEl.dataset.id;
  const container = document.getElementById("stars-" + dim + "-" + id);
  container.querySelectorAll(".star").forEach((s, i) => {
    s.classList.toggle("filled", i < val);
  });
  const valEl = document.getElementById("val-" + dim + "-" + id);
  if (valEl) valEl.textContent = val + "/5";
  // Store selection on the container for submitRating to read
  container.dataset.selected = val;
}

function submitRating(arxivId) {
  const dims = ["relevance", "quality", "novelty"];
  const payload = { arxiv_id: arxivId };
  dims.forEach(dim => {
    const container = document.getElementById("stars-" + dim + "-" + arxivId);
    if (container && container.dataset.selected) {
      payload[dim] = parseInt(container.dataset.selected);
    }
  });

  fetch("/rate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then(r => r.json())
    .then(data => {
      if (data.status === "ok") {
        // Mark the toggle button as rated
        const card = document.getElementById("card-" + arxivId);
        if (card) {
          const btn = card.querySelector(".rate-toggle-btn");
          if (btn) { btn.textContent = "✓ Rated"; btn.classList.add("rated"); }
        }
        // Hide the panel
        const panel = document.getElementById("rating-" + arxivId);
        if (panel) panel.style.display = "none";
      }
    })
    .catch(err => console.error("Rating failed:", err));
}

// --- Vote (helpful / not relevant) ---

function submitVote(arxivId, vote, btn) {
  fetch("/vote", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({arxiv_id: arxivId, vote}),
  })
    .then(r => r.json())
    .then(data => {
      if (data.status === "ok") {
        const container = btn.closest(".vote-buttons");
        if (container) {
          container.querySelectorAll(".vote-btn").forEach(b => b.classList.remove("voted"));
        }
        btn.classList.add("voted");
      }
    })
    .catch(() => { btn.textContent += " (failed)"; });
}

// --- On-demand summary ---

function loadSummary(arxivId, btn) {
  btn.textContent = "Generating...";
  btn.disabled = true;
  fetch("/summarize/" + arxivId, { method: "POST" })
    .then(r => r.json())
    .then(data => {
      if (data.summary) {
        const card = document.getElementById("card-" + arxivId);
        const abstract = card.querySelector(".paper-abstract");
        const p = document.createElement("p");
        p.className = "paper-summary";
        p.textContent = data.summary;
        abstract.replaceWith(p);
        btn.remove();
      } else {
        btn.textContent = "Summary unavailable";
      }
    })
    .catch(() => { btn.textContent = "Error"; });
}

// --- Show/hide other papers ---

function toggleOthers(btn) {
  const section = document.getElementById("other-papers");
  if (section.classList.toggle("collapsed")) {
    btn.textContent = "Show";
  } else {
    btn.textContent = "Hide";
  }
}

// --- Trigger pipeline run + live log stream ---

let _logEventSource = null;

function runNow() {
  const btn = document.getElementById("run-now-btn");
  const dateInput = document.getElementById("run-date-input");
  const targetDate = dateInput ? dateInput.value : null;

  btn.disabled = true;
  btn.textContent = "Running…";

  // Open log console immediately
  openLog();
  const dateMsg = targetDate ? ` for ${targetDate}` : "";
  // Fetch LLM-generated greeting, then kick off the pipeline
  fetch("/api/greeting")
    .then(r => r.json())
    .then(g => appendLog({type:"log", ts: now(), emoji: g.emoji || "✨", step: null, msg: g.msg || "", level:"INFO", greeting: true}))
    .catch(() => {})
    .finally(() => {
      appendLog({type:"log", ts: now(), emoji:"🚀", step:"Triggering pipeline", msg:`Sending request${dateMsg}…`, level:"INFO"});

      const body = targetDate ? JSON.stringify({ target_date: targetDate }) : "{}";
      fetch("/run-now", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      })
        .then(r => r.json())
        .then(data => {
          if (data.status === "already_running") {
            appendLog({type:"log", ts:now(), emoji:"⚠️", step:null, msg:"Pipeline already running", level:"WARNING"});
          } else {
            startLogStream();
            pollUntilDone(btn, data.target_date);
          }
        })
        .catch(() => { btn.textContent = "Error — try again"; btn.disabled = false; });
    });
}

function startLogStream() {
  if (_logEventSource) { _logEventSource.close(); }
  _logEventSource = new EventSource("/log-stream");
  _logEventSource.onmessage = (e) => {
    const data = JSON.parse(e.data);
    if (data.type === "log") appendLog(data);
  };
  _logEventSource.onerror = () => {
    // SSE disconnected — this is fine after pipeline ends
  };
}

function pollUntilDone(btn, targetDate) {
  const interval = setInterval(() => {
    fetch("/pipeline-status")
      .then(r => r.json())
      .then(data => {
        if (!data.running) {
          clearInterval(interval);
          if (_logEventSource) { _logEventSource.close(); _logEventSource = null; }
          appendLog({type:"log", ts:now(), emoji:"✅", step:"Done", msg:"Reloading page…", level:"INFO"});
          document.getElementById("log-status").textContent = "Complete";
          btn.textContent = "Done! Reloading…";
          // If a specific date was requested, go there directly;
          // otherwise redirect to the most recent date with papers.
          if (targetDate && targetDate !== new Date().toISOString().slice(0,10)) {
            setTimeout(() => window.location.assign(`/?date=${targetDate}`), 2000);
          } else {
            fetch("/api/last-date")
              .then(r => r.json())
              .then(d => {
                const url = d.date ? `/?date=${d.date}` : "/";
                setTimeout(() => window.location.assign(url), 2000);
              })
              .catch(() => {
                setTimeout(() => window.location.assign("/"), 2000);
              });
          }
        }
      });
  }, 2000);
}

function now() {
  return new Date().toTimeString().slice(0,8);
}

function openLog() {
  const panel     = document.getElementById("log-console");
  const headerBtn = document.getElementById("log-toggle-btn");
  const fab       = document.getElementById("log-fab");
  if (panel)     { panel.style.display = "flex"; }
  if (headerBtn) { headerBtn.style.display = "inline-block"; headerBtn.textContent = "Hide Log"; }
  if (fab)       { fab.style.display = "none"; }
}

function toggleLog() {
  const panel     = document.getElementById("log-console");
  const headerBtn = document.getElementById("log-toggle-btn");
  const fab       = document.getElementById("log-fab");
  if (!panel) return;
  const visible = panel.style.display !== "none";
  panel.style.display = visible ? "none" : "flex";
  if (headerBtn) { headerBtn.textContent = visible ? "Show Log" : "Hide Log"; }
  // FAB always visible; hide it only while log is open
  if (fab) { fab.style.display = visible ? "flex" : "none"; }
}

function appendLog(entry) {
  const body = document.getElementById("log-body");
  if (!body) return;

  const row = document.createElement("div");
  row.className = `log-entry level-${entry.level || "INFO"}${entry.step ? " step-highlight" : ""}${entry.greeting ? " greeting" : ""}`;

  row.innerHTML =
    `<span class="log-ts">${entry.ts}</span>` +
    `<span class="log-emoji">${entry.emoji || "•"}</span>` +
    (entry.step ? `<span class="log-step">${entry.step}</span>` : `<span class="log-step"></span>`) +
    `<span class="log-msg">${entry.msg}</span>`;

  body.appendChild(row);

  // Auto-scroll to bottom only if user hasn't scrolled up to read earlier entries
  const distFromBottom = body.scrollHeight - body.scrollTop - body.clientHeight;
  if (distFromBottom < 60) {
    body.scrollTop = body.scrollHeight;
  }

  // Update status bar with latest step
  if (entry.step) {
    const status = document.getElementById("log-status");
    if (status) status.textContent = entry.step;
  }
}
