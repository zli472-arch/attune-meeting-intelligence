const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const state = {
  meetings: [],
  current: null,
  insights: null,
  transcript: [],
  messages: [],
  capabilities: null,
  activeTab: "ask",
  loadingChat: false,
  loadToken: 0,
};

const palette = ["#c6ddd3", "#dfc8ba", "#cbd6e4", "#e2d6ae", "#d8cce2", "#c6dcb9"];

document.addEventListener("DOMContentLoaded", init);

async function init() {
  if (new URLSearchParams(window.location.search).has("capture")) {
    document.body.classList.add("capture");
  }
  bindEvents();
  try {
    const [meetingData, capabilities] = await Promise.all([
      api("/api/meetings"),
      api("/api/capabilities"),
    ]);
    state.meetings = meetingData.items;
    state.capabilities = capabilities;
    renderCapabilities();
    renderMeetingList();
    if (state.meetings.length) await selectMeeting(state.meetings[0].id);
    else renderNoMeetings();
  } catch (error) {
    showToast(error.message || "Could not load Attune.", "error");
    $("#meeting-list").innerHTML = '<div class="empty-sidebar">Unable to load meetings.<br>Refresh to try again.</div>';
  }
}

function bindEvents() {
  $("#open-upload").addEventListener("click", openUpload);
  $("#close-upload").addEventListener("click", closeUpload);
  $("#upload-modal").addEventListener("click", (event) => {
    if (event.target === $("#upload-modal")) closeUpload();
  });
  $("#upload-form").addEventListener("submit", uploadMeeting);
  $("#transcript-file").addEventListener("change", showSelectedFile);
  const dropZone = $("#drop-zone");
  ["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
  }));
  dropZone.addEventListener("drop", (event) => {
    const input = $("#transcript-file");
    if (event.dataTransfer.files.length) {
      input.files = event.dataTransfer.files;
      showSelectedFile();
    }
  });

  $("#chat-form").addEventListener("submit", sendQuestion);
  $("#chat-input").addEventListener("input", autoGrowComposer);
  $("#chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      $("#chat-form").requestSubmit();
    }
  });
  $("#suggestion-grid").addEventListener("click", (event) => {
    const button = event.target.closest("[data-question]");
    if (button) ask(button.dataset.question);
  });
  $("#message-list").addEventListener("click", handleCitationClick);
  $("#source-list").addEventListener("click", handleCitationClick);

  $$(".tab").forEach((button) => button.addEventListener("click", () => switchTab(button.dataset.tab)));
  $$("[data-open-tab]").forEach((button) => button.addEventListener("click", () => {
    switchTab(button.dataset.openTab);
    const target = $(`#${button.dataset.section}-section`);
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  $("#transcript-search").addEventListener("input", renderTranscript);
  $("#meeting-search").addEventListener("input", renderMeetingList);
  $("#focus-search").addEventListener("click", () => {
    $("#meeting-search-wrap").classList.toggle("open");
    $("#meeting-search").focus();
  });
  $("#delete-meeting").addEventListener("click", deleteCurrentMeeting);

  $("#mobile-menu").addEventListener("click", openSidebar);
  $("#sidebar-close").addEventListener("click", closeSidebar);
  $("#sidebar-scrim").addEventListener("click", closeSidebar);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeUpload();
      closeSidebar();
    }
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "u") {
      event.preventDefault();
      openUpload();
    }
  });
}

async function selectMeeting(id) {
  const token = ++state.loadToken;
  const meeting = state.meetings.find((item) => item.id === id);
  if (!meeting) return;
  state.current = meeting;
  state.insights = null;
  state.transcript = [];
  state.messages = [];
  renderMeetingList();
  renderMeetingHeader();
  renderInsightsLoading();
  renderMessages();
  closeSidebar();
  try {
    const [insights, transcript, messages] = await Promise.all([
      api(`/api/meetings/${id}/insights`),
      api(`/api/meetings/${id}/transcript`),
      api(`/api/meetings/${id}/messages`),
    ]);
    if (token !== state.loadToken) return;
    state.insights = insights;
    state.transcript = transcript.items;
    state.messages = messages.items;
    renderInsights();
    renderTranscript();
    renderMessages();
  } catch (error) {
    if (token === state.loadToken) showToast(error.message, "error");
  }
}

function renderCapabilities() {
  if (!state.capabilities) return;
  $("#mode-name").textContent = state.capabilities.ai_enabled ? "AI grounded mode" : "Local demo mode";
  $("#mode-detail").textContent = state.capabilities.ai_enabled
    ? state.capabilities.answer_model
    : "No API key required";
}

function renderMeetingList() {
  const query = ($("#meeting-search")?.value || "").trim().toLowerCase();
  const items = state.meetings.filter((meeting) => meeting.title.toLowerCase().includes(query));
  $("#meeting-list").innerHTML = items.length
    ? items.map((meeting) => `
      <button class="meeting-item ${state.current?.id === meeting.id ? "active" : ""}" data-meeting-id="${meeting.id}">
        <strong>${escapeHTML(meeting.title)}</strong>
        <span class="meeting-item-meta"><span>${escapeHTML(meeting.relative_date)}</span><i></i><span>${escapeHTML(meeting.duration_label)}</span></span>
      </button>`).join("")
    : '<div class="empty-sidebar">No meetings match your search.</div>';
  $$('[data-meeting-id]', $("#meeting-list")).forEach((button) => {
    button.addEventListener("click", () => selectMeeting(button.dataset.meetingId));
  });
}

function renderMeetingHeader() {
  const meeting = state.current;
  if (!meeting) return;
  document.title = `${meeting.title} · Attune`;
  $("#crumb-title").textContent = meeting.title;
  $("#meeting-title").textContent = meeting.title;
  $("#meeting-date").textContent = `MEETING · ${formatDate(meeting.meeting_date).toUpperCase()}`;
  $("#meeting-duration").textContent = meeting.duration_label;
  $("#meeting-speaker-count").textContent = `${meeting.speakers.length} speakers`;
  $("#meeting-word-count").textContent = `${Number(meeting.word_count).toLocaleString()} words`;
  $("#avatar-stack").innerHTML = meeting.speakers.slice(0, 5).map((speaker, index) =>
    `<span class="avatar" title="${escapeHTML(speaker)}" style="background:${palette[index % palette.length]}">${initials(speaker)}</span>`
  ).join("") + (meeting.speakers.length > 5 ? `<span class="avatar more">+${meeting.speakers.length - 5}</span>` : "");
}

function renderInsightsLoading() {
  $("#summary-card").textContent = "";
  $("#summary-card").classList.add("skeleton-block");
  ["decision", "action", "risk"].forEach((name) => $(`#${name}-count`).textContent = "—");
  $("#topic-list").innerHTML = "<span>Loading</span>";
  $("#highlight-count").textContent = "0";
  $("#source-section").classList.add("hidden");
}

function renderInsights() {
  const insight = state.insights;
  if (!insight) return;
  $("#summary-card").classList.remove("skeleton-block");
  $("#summary-card").textContent = insight.summary;
  $("#full-summary").textContent = insight.summary;
  $("#decision-count").textContent = insight.decisions.length;
  $("#action-count").textContent = insight.actions.length;
  $("#risk-count").textContent = insight.risks.length;
  const total = insight.decisions.length + insight.actions.length + insight.risks.length;
  $("#highlight-count").textContent = total;
  $("#topic-list").innerHTML = insight.topics.length
    ? insight.topics.map((topic) => `<span>${escapeHTML(topic)}</span>`).join("")
    : "<span>No repeated topics</span>";
  renderHighlightList("decisions", insight.decisions);
  renderHighlightList("actions", insight.actions);
  renderHighlightList("risks", insight.risks);
}

function renderHighlightList(name, items) {
  $(`#${name}-badge`).textContent = items.length;
  $(`#${name}-list`).innerHTML = items.length ? items.map((item, index) => `
    <article class="highlight-item">
      <p>${escapeHTML(item.text)}</p>
      <div class="highlight-item-meta">
        <span class="mini-avatar" style="background:${palette[index % palette.length]}">${initials(item.speaker)}</span>
        <strong>${escapeHTML(item.speaker)}</strong><span>·</span><span>${escapeHTML(item.timestamp)}</span>
        ${item.due ? `<span class="due-chip">${escapeHTML(item.due)}</span>` : ""}
      </div>
    </article>`).join("") : '<div class="highlight-empty">No explicit items were detected.<br>Ask Attune to inspect the discussion in context.</div>';
}

function renderMessages() {
  const empty = state.messages.length === 0 && !state.loadingChat;
  $("#chat-empty").style.display = empty ? "block" : "none";
  $("#message-list").innerHTML = state.messages.map((message, index) => {
    if (message.role === "user") return `<article class="message user"><div class="user-bubble">${escapeHTML(message.content)}</div></article>`;
    const confidence = Number(message.confidence || 0);
    const latency = message.timing?.total_ms ?? message.latency_ms;
    return `<article class="message assistant" data-message-index="${index}">
      <div class="assistant-message">
        <span class="assistant-avatar"><i></i><i></i><i></i></span>
        <div class="assistant-body">
          <div class="assistant-label">Attune</div>
          <div class="answer-copy">${renderAnswer(message.content)}</div>
          <div class="message-meta">
            <span class="${confidence >= .7 ? "confidence-high" : ""}">${confidence ? confidenceLabel(confidence) : "Grounded answer"}</span>
            ${message.sources?.length ? `<i></i><span>${message.sources.length} cited moments</span>` : ""}
            ${latency != null ? `<i></i><span>${formatLatency(latency)}</span>` : ""}
          </div>
        </div>
      </div>
    </article>`;
  }).join("") + (state.loadingChat ? typingTemplate() : "");

  const latest = [...state.messages].reverse().find((message) => message.role === "assistant" && message.sources?.length);
  if (latest) renderSourceRail(latest);
  requestAnimationFrame(() => { $("#chat-scroll").scrollTop = $("#chat-scroll").scrollHeight; });
}

function renderAnswer(content) {
  const lines = String(content).split("\n");
  const rendered = [];
  let listOpen = false;
  const citations = (value) => value.replace(/\[S(\d+)\]/g, (_, number) => `<button class="citation" data-citation="S${number}">S${number}</button>`);
  for (const raw of lines) {
    const line = citations(escapeHTML(raw.trim()));
    if (raw.trim().startsWith("- ")) {
      if (!listOpen) { rendered.push("<ul>"); listOpen = true; }
      rendered.push(`<li>${line.slice(2)}</li>`);
    } else {
      if (listOpen) { rendered.push("</ul>"); listOpen = false; }
      if (line) rendered.push(`<p>${line}</p>`);
    }
  }
  if (listOpen) rendered.push("</ul>");
  return rendered.join("");
}

function typingTemplate() {
  return `<article class="message assistant"><div class="assistant-message"><span class="assistant-avatar"><i></i><i></i><i></i></span><div class="assistant-body"><div class="assistant-label">Attune is reading</div><span class="typing"><i></i><i></i><i></i></span></div></div></article>`;
}

async function sendQuestion(event) {
  event.preventDefault();
  const input = $("#chat-input");
  const question = input.value.trim();
  if (!question || !state.current || state.loadingChat) return;
  const history = state.messages.slice(-8).map(({ role, content }) => ({ role, content }));
  state.messages.push({ role: "user", content: question, sources: [] });
  state.loadingChat = true;
  input.value = "";
  autoGrowComposer();
  $("#send-button").disabled = true;
  renderMessages();
  try {
    const result = await api(`/api/meetings/${state.current.id}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history }),
    });
    state.messages.push({
      id: result.id,
      role: "assistant",
      content: result.answer,
      sources: result.sources,
      confidence: result.confidence,
      timing: result.timing,
    });
  } catch (error) {
    showToast(error.message || "The answer could not be generated.", "error");
  } finally {
    state.loadingChat = false;
    $("#send-button").disabled = false;
    renderMessages();
    input.focus();
  }
}

function ask(question) {
  $("#chat-input").value = question;
  $("#chat-form").requestSubmit();
}

function renderSourceRail(message) {
  const section = $("#source-section");
  section.classList.remove("hidden");
  $("#source-confidence").textContent = confidenceLabel(Number(message.confidence || 0));
  $("#source-list").innerHTML = message.sources.slice(0, 4).map((source) => `
    <button class="source-card" data-citation="${source.citation}" data-message-id="${message.id || ""}">
      <span class="source-index">${source.citation}</span>
      <span><strong>${escapeHTML(source.speakers)}</strong><small>${escapeHTML(source.timestamp)} · ${escapeHTML(trimSnippet(source.snippet, 70))}</small></span>
    </button>`).join("");
}

function handleCitationClick(event) {
  const button = event.target.closest("[data-citation]");
  if (!button) return;
  let sources = [];
  const article = button.closest("[data-message-index]");
  if (article) sources = state.messages[Number(article.dataset.messageIndex)]?.sources || [];
  if (!sources.length) {
    const latest = [...state.messages].reverse().find((message) => message.role === "assistant" && message.sources?.length);
    sources = latest?.sources || [];
  }
  const source = sources.find((item) => item.citation === button.dataset.citation);
  if (source) openSource(source);
}

function openSource(source) {
  switchTab("transcript");
  const start = parseTimestamp(source.timestamp);
  const end = parseTimestamp(source.end_timestamp || source.timestamp);
  const target = state.transcript.find((turn) => turn.start_seconds >= start && turn.start_seconds <= end)
    || state.transcript.reduce((closest, turn) => Math.abs(turn.start_seconds - start) < Math.abs((closest?.start_seconds ?? Infinity) - start) ? turn : closest, null);
  if (!target) return;
  requestAnimationFrame(() => {
    const element = $(`[data-turn-ordinal="${target.ordinal}"]`);
    if (!element) return;
    element.classList.add("highlighted");
    element.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => element.classList.remove("highlighted"), 1800);
  });
}

function renderTranscript() {
  const query = ($("#transcript-search").value || "").trim();
  const lowered = query.toLowerCase();
  const turns = state.transcript.filter((turn) => !lowered || `${turn.speaker} ${turn.content}`.toLowerCase().includes(lowered));
  $("#transcript-list").innerHTML = turns.length ? turns.map((turn, index) => `
    <article class="transcript-turn" data-turn-ordinal="${turn.ordinal}">
      <span class="turn-time">${formatSeconds(turn.start_seconds)}</span>
      <span class="turn-avatar" style="background:${palette[index % palette.length]}">${initials(turn.speaker)}</span>
      <strong class="turn-speaker">${escapeHTML(turn.speaker)}</strong>
      <div class="turn-copy">${highlight(escapeHTML(turn.content), query)}</div>
    </article>`).join("") : '<div class="highlight-empty">No transcript moments match that search.</div>';
}

function switchTab(tab) {
  state.activeTab = tab;
  $$(".tab").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${tab}`));
  if (tab === "transcript") renderTranscript();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function openUpload() {
  $("#upload-modal").hidden = false;
  document.body.style.overflow = "hidden";
  const dateInput = $('#upload-form input[name="meeting_date"]');
  if (!dateInput.value) dateInput.value = new Date().toISOString().slice(0, 10);
}

function closeUpload() {
  $("#upload-modal").hidden = true;
  document.body.style.overflow = "";
}

function showSelectedFile() {
  const file = $("#transcript-file").files[0];
  if (!file) return;
  $("#drop-title").textContent = file.name;
  $("#drop-detail").textContent = `${formatBytes(file.size)} · ready to index`;
}

async function uploadMeeting(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#upload-button");
  if (!$("#transcript-file").files.length) return;
  button.disabled = true;
  button.querySelector("span").textContent = "Indexing conversation…";
  try {
    const meeting = await api("/api/meetings", { method: "POST", body: new FormData(form) });
    state.meetings.unshift(meeting);
    form.reset();
    $("#drop-title").textContent = "Drop a transcript here";
    $("#drop-detail").textContent = "or choose a .txt, .md, or .vtt file · 2 MB max";
    closeUpload();
    renderMeetingList();
    await selectMeeting(meeting.id);
    showToast("Transcript indexed and ready to explore.");
  } catch (error) {
    showToast(error.message || "The transcript could not be indexed.", "error");
  } finally {
    button.disabled = false;
    button.querySelector("span").textContent = "Index transcript";
  }
}

async function deleteCurrentMeeting() {
  if (!state.current) return;
  const title = state.current.title;
  if (!window.confirm(`Delete “${title}” and its conversation history?`)) return;
  try {
    await api(`/api/meetings/${state.current.id}`, { method: "DELETE" });
    state.meetings = state.meetings.filter((meeting) => meeting.id !== state.current.id);
    state.current = null;
    renderMeetingList();
    if (state.meetings.length) await selectMeeting(state.meetings[0].id);
    else renderNoMeetings();
    showToast("Meeting deleted.");
  } catch (error) {
    showToast(error.message, "error");
  }
}

function renderNoMeetings() {
  $("#meeting-list").innerHTML = '<div class="empty-sidebar">No meetings yet.<br>Add a transcript to begin.</div>';
  $("#meeting-title").textContent = "Your meeting intelligence workspace";
  $("#crumb-title").textContent = "No meetings";
  $("#chat-empty").style.display = "block";
}

function openSidebar() { $("#sidebar").classList.add("open"); $("#sidebar-scrim").classList.add("open"); }
function closeSidebar() { $("#sidebar").classList.remove("open"); $("#sidebar-scrim").classList.remove("open"); }

function autoGrowComposer() {
  const input = $("#chat-input");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 100)}px`;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (response.status === 204) return null;
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const body = isJson ? await response.json() : await response.text();
  if (!response.ok) throw new Error(body?.detail || body || `Request failed (${response.status})`);
  return body;
}

function showToast(message, type = "success") {
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.innerHTML = `<i></i><span>${escapeHTML(message)}</span>`;
  $("#toast-region").appendChild(toast);
  setTimeout(() => toast.remove(), 4200);
}

function initials(name) {
  return escapeHTML(name.split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase());
}

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  })[character]);
}

function formatDate(value) {
  const parsed = new Date(`${value}T12:00:00`);
  return new Intl.DateTimeFormat("en", { weekday: "short", month: "long", day: "numeric", year: "numeric" }).format(parsed);
}

function formatSeconds(total) {
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}` : `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function parseTimestamp(value) {
  return String(value).split(":").reverse().reduce((total, part, index) => total + Number(part) * (60 ** index), 0);
}

function formatLatency(milliseconds) {
  return milliseconds < 1000 ? `${milliseconds} ms` : `${(milliseconds / 1000).toFixed(1)} s`;
}

function formatBytes(bytes) {
  return bytes < 1000 ? `${bytes} B` : bytes < 1_000_000 ? `${(bytes / 1000).toFixed(1)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`;
}

function confidenceLabel(score) {
  if (score >= .78) return "High confidence";
  if (score >= .58) return "Good evidence";
  return "Review sources";
}

function trimSnippet(value, limit) {
  const clean = String(value).replace(/^\[[\d:]+\]\s*/, "");
  return clean.length > limit ? `${clean.slice(0, limit).trim()}…` : clean;
}

function highlight(escapedValue, query) {
  if (!query) return escapedValue;
  const safe = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return escapedValue.replace(new RegExp(`(${safe})`, "ig"), "<mark>$1</mark>");
}
