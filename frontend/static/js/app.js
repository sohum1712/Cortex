/** app.js — the Cortex workspace: projects, sources, chats and answers. */
"use strict";

(() => {
  const { $, el, icon, markdown, citations, plainText, margin } = window.Cortex;

  const chat = $("chat");
  const scroller = $("scroll");
  const question = $("question");
  const sendButton = $("send");
  const state = { project: null, chat: null, projects: [], chats: [], sources: [], messages: [],
    plan: null, used: 0, user: null, streaming: null, busy: false,
    scope: new Set() }; // ids of the files to search; empty means all of them

  // ── Server ───────────────────────────────────────────────────────────────
  const OFFLINE = "Cannot reach the Cortex server. Check that it is running, then reload.";
  async function api(url, options) {
    const response = await fetch(url, options).catch(() => { throw new Error(OFFLINE); });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }
  const sendJson = (url, body, method = "POST") =>
    api(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const projectUrl = (path = "") => `/api/projects/${state.project}${path}`;

  // ── Feedback ─────────────────────────────────────────────────────────────
  let toastTimer;
  function toast(message, type = "info") {
    const box = $("toast");
    box.textContent = message;
    box.className = `toast ${type}`;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, type === "error" ? 6000 : 3500);
  }

  /** Returns false if cancelled; the typed text when `value` is given; else true. */
  function dialog(text, { label = "OK", value, danger = false } = {}) {
    const box = $("dialog");
    const input = $("dialog-input");
    const yes = $("dialog-yes");
    $("dialog-text").textContent = text;
    input.hidden = value === undefined;
    input.required = value !== undefined;
    input.value = value || "";
    yes.textContent = label;
    yes.className = `btn ${danger ? "btn-danger" : "btn-primary"}`;
    box.returnValue = "no";
    box.showModal();
    return new Promise((resolve) => box.addEventListener("close", () => {
      if (box.returnValue !== "yes") resolve(false);
      else resolve(value === undefined ? true : input.value.trim());
    }, { once: true }));
  }

  // ── Layout state ─────────────────────────────────────────────────────────
  function refresh() {
    const count = state.sources.length;
    const hasChat = chat.childElementCount > 0;
    const current = state.chats.find((c) => c.id === state.chat);
    $("welcome").hidden = count > 0 || hasChat;
    $("ready").hidden = count === 0 || hasChat;
    $("topbar-title").textContent = current && hasChat ? current.title
      : count ? `${count} source${count > 1 ? "s" : ""} ready` : "No sources yet";
    $("source-count").textContent = count;
    $("chat-count").textContent = state.chats.length;
    $("topbar-title").hidden = !hasChat;
    $("export-chat").hidden = state.messages.length === 0;
    question.disabled = count === 0;
    question.placeholder = count ? "Ask about your documents…" : "Add a source to start asking";
    updateSendButton();
  }

  function updateSendButton() {
    const streaming = Boolean(state.streaming);
    sendButton.disabled = !streaming && (!question.value.trim() || question.disabled);
    sendButton.setAttribute("aria-label", streaming ? "Stop answering" : "Send");
    sendButton.querySelector("use").setAttribute("href", streaming ? "#i-stop" : "#i-send");
  }

  function listItem({ iconName, title, detail, active, onOpen, onRemove, lead }) {
    const meta = el(onOpen ? "button" : "div", { className: "meta" },
      el("span", { className: "name", textContent: title, title }));
    if (detail) meta.append(el("small", { textContent: detail }));
    if (onOpen) { meta.type = "button"; meta.addEventListener("click", onOpen); }
    const remove = el("button", { className: "icon-btn", type: "button", title: "Delete" }, icon("trash"));
    remove.setAttribute("aria-label", `Delete ${title}`);
    remove.addEventListener("click", onRemove);
    return el("li", { className: active ? "active" : "" }, lead || icon(iconName), meta, remove);
  }

  function setSources(sources) {
    state.sources = sources;
    state.scope = new Set([...state.scope].filter((id) => sources.some((x) => x.id === id)));
    $("source-list").replaceChildren(...sources.map((source) => {
      const tick = el("input", { type: "checkbox", checked: !state.scope.size || state.scope.has(source.id) });
      tick.setAttribute("aria-label", `Search in ${source.name}`);
      tick.hidden = sources.length < 2;
      tick.addEventListener("change", () => {
        const chosen = new Set(state.scope.size ? state.scope : sources.map((x) => x.id));
        tick.checked ? chosen.add(source.id) : chosen.delete(source.id);
        if (!chosen.size) { tick.checked = true; toast("Keep at least one file selected."); return; }
        state.scope = chosen.size === sources.length ? new Set() : chosen;
        renderScope();
      });
      return listItem({
        lead: sources.length > 1 ? tick : null,
        iconName: source.kind === "url" ? "link" : "file",
        title: source.name,
        detail: `${source.chunks} passage${source.chunks > 1 ? "s" : ""}`,
        onRemove: () => removeSource(source),
      });
    }));
    if (!sources.length) $("source-list").append(el("li", { className: "empty", textContent: "Nothing added yet." }));
    renderScope();
    refresh();
  }

  function renderScope() {
    const names = state.sources.filter((x) => state.scope.has(x.id)).map((x) => x.name);
    $("scope").hidden = !names.length;
    $("scope-text").textContent = names.length === 1 ? `Searching only ${names[0]}`
      : `Searching ${names.length} of ${state.sources.length} files`;
  }

  function renderChats() {
    for (const id of ["chat-list", "rail-chats"]) {
      const list = $(id);
      list.replaceChildren(...state.chats.map((item) => listItem({
        iconName: "chat",
        title: item.title,
        active: item.id === state.chat,
        onOpen: () => load({ chat: item.id }),
        onRemove: () => removeChat(item),
      })));
      if (!state.chats.length) list.append(el("li", { className: "empty", textContent: "No chats yet." }));
    }
  }

  function renderAccount() {
    const { plan, used, user } = state;
    $("plan-label").textContent = `${plan.label} plan`;
    $("usage-label").textContent = `${used} / ${plan.questions} today`;
    $("usage-bar").max = plan.questions;
    $("usage-bar").value = Math.min(used, plan.questions);
    $("account-link").href = user ? "/account" : "/signup";
    $("account-link").replaceChildren(...(user ? [
      user.avatar
        ? el("img", { className: "avatar", src: user.avatar, alt: "", referrerPolicy: "no-referrer" })
        : el("span", { className: "avatar", textContent: (user.name || user.email)[0].toUpperCase() }),
      el("span", { textContent: user.name || user.email }),
    ] : ["Create a free account"]));
    $("verify-banner").hidden = !user || user.verified;
    $("login-link").hidden = Boolean(user);
  }

  function showTab(name) {
    for (const tab of ["sources", "chats"]) {
      $(`tab-${tab}`).setAttribute("aria-selected", String(tab === name));
      $(`panel-${tab}`).hidden = tab !== name;
    }
  }

  /** Fetch everything for a project or chat and redraw. */
  async function load({ project, chat: chatId } = {}) {
    state.streaming?.abort();
    if (project && project !== state.project) state.scope.clear();
    const query = new URLSearchParams();
    if (project) query.set("project", project);
    if (chatId) query.set("chat", chatId);
    const data = await api(`/api/state?${query}`);
    Object.assign(state, {
      project: data.project, chat: data.chat, projects: data.projects, chats: data.chats,
      plan: data.plan, used: data.used, user: data.user,
    });
    $("project").replaceChildren(...data.projects.map((p) =>
      el("option", { value: p.id, textContent: p.name, selected: p.id === data.project })));
    history.replaceState(null, "", data.chat ? `?chat=${data.chat}` : `?project=${data.project}`);
    renderHistory(data.messages);
    renderChats();
    renderAccount();
    setSources(data.sources);
    sidebar(false);
    toBottom();
    return data;
  }

  const report = (error) => toast(error.message, "error");

  function sidebar(open) {
    $("sidebar").classList.toggle("open", open);
    $("backdrop").hidden = !open;
  }

  const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 120;
  const toBottom = () => { scroller.scrollTop = scroller.scrollHeight; };
  const jumpButton = () => { $("jump").hidden = nearBottom() || !chat.childElementCount; };

  // ── Answer cards ─────────────────────────────────────────────────────────
  function addActions(card, answer, passages, prompt) {
    const copy = el("button", { className: "link-btn", type: "button" }, icon("copy"), "Copy");
    copy.addEventListener("click", () =>
      navigator.clipboard.writeText(plainText(answer, passages)).then(() => toast("Answer copied."), () => toast("Copy failed.", "error")));
    const retry = el("button", { className: "link-btn", type: "button" }, icon("retry"), "Ask again");
    retry.addEventListener("click", () => ask(prompt));
    card.append(el("div", { className: "actions" }, copy, retry));
  }

  function addUserMessage(text) {
    chat.append(el("div", { className: "msg user" }, el("p", { textContent: text })));
  }

  function addAnswerCard() {
    const body = el("div", { className: "answer" });
    const card = el("article", { className: "msg assistant" }, body);
    chat.append(card);
    return { card, body };
  }

  function finishAnswer(card, body, answer, passages, prompt) {
    markdown(body, answer);
    citations(card, body, answer, passages, prompt);
    addActions(card, answer, passages, prompt);
    state.messages.push({ role: "user", content: prompt }, { role: "assistant", content: answer, sources: passages });
  }

  const clearFollowups = () => chat.querySelectorAll(".followups").forEach((node) => node.remove());

  function addFollowups(card, questions) {
    card.append(el("div", { className: "followups" }, el("small", { textContent: "Ask next" }),
      ...questions.map((text) => {
        const button = el("button", { type: "button" }, el("span", { textContent: text }), icon("send"));
        button.addEventListener("click", () => ask(text));
        return button;
      })));
  }

  function renderHistory(messages) {
    chat.replaceChildren();
    margin([]);
    state.messages = [];
    for (let i = 0; i + 1 < messages.length; i += 2) {
      addUserMessage(messages[i].content);
      const { card, body } = addAnswerCard();
      finishAnswer(card, body, messages[i + 1].content, messages[i + 1].sources || [], messages[i].content);
    }
  }

  const chatTitle = (text) => {
    const line = text.replace(/\s+/g, " ");
    return line.length > 60 ? `${line.slice(0, 59)}…` : line;
  };

  // ── Asking ───────────────────────────────────────────────────────────────
  async function ask(prompt) {
    prompt = prompt.trim();
    if (!prompt || state.streaming) return;
    if (!state.sources.length) { toast("Add a source first."); return; }

    const controller = new AbortController();
    state.streaming = controller;
    if (!state.chat) {
      try {
        const created = await sendJson(projectUrl("/chats"));
        state.chat = created.id;
        state.chats.unshift(created);
      } catch (error) {
        state.streaming = null;
        report(error);
        return;
      }
    }
    const chatId = state.chat;
    question.value = "";
    grow();
    clearFollowups();
    addUserMessage(prompt);
    const { card, body } = addAnswerCard();
    const status = el("small", { textContent: "Searching your documents" });
    body.append(el("div", { className: "thinking", role: "status" },
      el("span", { className: "typing" }, el("i"), el("i"), el("i")), status));
    refresh();
    toBottom();

    let answer = "";
    let passages = [];
    let followups = [];
    let finished = false;
    let frame = 0;
    try {
      const response = await fetch(`/api/chats/${chatId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: prompt, sources: [...state.scope] }),
        signal: controller.signal,
      }).catch((error) => { throw error.name === "AbortError" ? error : new Error(OFFLINE); });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || `Request failed (${response.status})`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop();
        for (const line of events) {
          if (!line.startsWith("data:")) continue;
          const event = JSON.parse(line.slice(5));
          if (event.error) throw new Error(event.error);
          if (event.sources) {
            passages = event.sources;
            const files = new Set(passages.map((p) => p.source)).size;
            status.textContent = `Reading ${passages.length} passage${passages.length === 1 ? "" : "s"} from ${files} file${files === 1 ? "" : "s"}`;
          }
          if (event.followups) followups = event.followups;
          if (event.done) finished = true;
          if (event.token) {
            answer += event.token;
            frame ||= requestAnimationFrame(() => {
              frame = 0;
              const follow = nearBottom();
              markdown(body, answer);
              if (follow) toBottom();
              jumpButton();
            });
          }
        }
      }
      if (!finished) throw new Error("The connection dropped before the answer finished.");
      cancelAnimationFrame(frame);
      const follow = nearBottom();
      finishAnswer(card, body, answer, passages, prompt);
      if (followups.length) addFollowups(card, followups);
      if (follow) toBottom();
    } catch (error) {
      cancelAnimationFrame(frame);
      if (error.name === "AbortError") {
        if (answer) finishAnswer(card, body, answer, passages, prompt);
        else body.replaceChildren();
        card.append(el("p", { className: "note", textContent: "Stopped." }));
      } else {
        if (answer) markdown(body, answer);
        else body.replaceChildren();
        const retry = el("button", { className: "link-btn", type: "button" }, icon("retry"), "Try again");
        retry.addEventListener("click", () => ask(prompt));
        card.append(el("p", { className: "error-note", textContent: error.message }), retry);
      }
    } finally {
      state.streaming = null;
      if (finished && state.chat === chatId) {
        state.used += 1;
        const item = state.chats.find((c) => c.id === chatId);
        if (item?.title === "New chat") item.title = chatTitle(prompt);
        history.replaceState(null, "", `?chat=${chatId}`);
        renderChats();
        renderAccount();
      }
      refresh();
      question.focus();
    }
  }

  // ── Adding and removing sources ──────────────────────────────────────────
  async function ingest(label, work) {
    if (state.busy) { toast("Please wait for the current upload to finish."); return; }
    state.busy = true;
    $("progress").textContent = label;
    $("progress").hidden = false;
    $("url-button").disabled = true;
    $("try-sample").disabled = true;
    try {
      const project = state.project;
      const data = await work();
      if (state.project !== project) return true;
      setSources(data.sources);
      const results = data.results || [];
      const failed = results.filter((r) => r.status === "error");
      if (failed.length) toast(failed.map((r) => `${r.name}: ${r.error}`).join(" · "), "error");
      else if (results.length && results.every((r) => r.status === "duplicate")) toast("Already added.");
      else toast("Ready. Ask your question.");
      if (failed.length < results.length || !results.length) sidebar(false);
      return !failed.length;
    } catch (error) {
      toast(error.message, "error");
      return false;
    } finally {
      state.busy = false;
      $("progress").hidden = true;
      $("url-button").disabled = false;
      $("try-sample").disabled = false;
    }
  }

  function upload(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    const limit = Number($("app").dataset.maxMb);
    if (files.reduce((sum, f) => sum + f.size, 0) > limit * 1024 * 1024) {
      toast(`Those files are larger than ${limit} MB.`, "error");
      return;
    }
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    ingest(`Reading ${files.length} file${files.length > 1 ? "s" : ""}…`,
      () => api(projectUrl("/upload"), { method: "POST", body: form }));
  }

  async function removeSource(source) {
    if (!(await dialog(`Remove "${source.name}" from this project?`, { label: "Remove", danger: true }))) return;
    try {
      setSources((await api(projectUrl(`/sources/${encodeURIComponent(source.id)}`), { method: "DELETE" })).sources);
    } catch (error) { report(error); }
  }

  async function removeChat(item) {
    if (!(await dialog(`Delete the chat "${item.title}"?`, { label: "Delete", danger: true }))) return;
    try {
      await api(`/api/chats/${item.id}`, { method: "DELETE" });
      await load({ project: state.project });
      showTab("chats");
    } catch (error) { report(error); }
  }

  async function newChat() {
    state.streaming?.abort();
    try {
      const created = await sendJson(projectUrl("/chats"));
      await load({ chat: created.id });
      question.focus();
    } catch (error) { report(error); }
  }

  async function newProject() {
    const name = await dialog("Name the new project", { label: "Create", value: "" });
    if (!name) return;
    try {
      await load({ project: (await sendJson("/api/projects", { name })).id });
      showTab("sources");
    } catch (error) { report(error); }
  }

  async function renameProject() {
    const current = state.projects.find((p) => p.id === state.project);
    const name = await dialog("Rename project", { label: "Save", value: current.name });
    if (!name) return;
    try {
      await sendJson(projectUrl(), { name }, "PATCH");
      await load({ project: state.project });
    } catch (error) { report(error); }
  }

  async function deleteProject() {
    const current = state.projects.find((p) => p.id === state.project);
    const text = `Delete "${current.name}" with its sources and chats? This cannot be undone.`;
    if (!(await dialog(text, { label: "Delete", danger: true }))) return;
    try {
      await api(projectUrl(), { method: "DELETE" });
      await load();
    } catch (error) { report(error); }
  }

  function exportChat() {
    const text = state.messages
      .map((m) => (m.role === "user" ? `## ${m.content}` : plainText(m.content, m.sources)))
      .join("\n\n");
    const url = URL.createObjectURL(new Blob([`# Cortex chat\n\n${text}\n`], { type: "text/markdown" }));
    el("a", { href: url, download: "cortex-chat.md" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // Answers shown before the Markdown libraries arrived are redrawn as formatted text.
  for (const id of ["lib-marked", "lib-purify"]) {
    $(id)?.addEventListener("load", () => {
      if (window.marked && window.DOMPurify && !state.streaming) renderHistory(state.messages);
    });
  }

  // ── Events ───────────────────────────────────────────────────────────────
  function grow() {
    question.style.height = "auto";
    question.style.height = `${Math.min(question.scrollHeight, 160)}px`;
  }

  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    if (state.streaming) state.streaming.abort();
    else ask(question.value);
  });
  question.addEventListener("input", () => { grow(); updateSendButton(); });
  question.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask(question.value);
    }
  });
  scroller.addEventListener("scroll", jumpButton, { passive: true });
  $("jump").addEventListener("click", toBottom);
  $("scope-all").addEventListener("click", () => { state.scope.clear(); setSources(state.sources); });
  $("suggestions").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) ask(button.textContent);
  });

  $("file-input").addEventListener("change", (event) => {
    upload(event.target.files);
    event.target.value = "";
  });
  $("url-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = $("url-input").value.trim();
    if (url && await ingest("Reading the web page…", () => sendJson(projectUrl("/url"), { urls: [url] }))) {
      $("url-input").value = "";
    }
  });
  $("try-sample").addEventListener("click", () =>
    ingest("Loading the sample…", () => sendJson(projectUrl("/sample"))));

  // drag and drop anywhere on the page
  const dragging = (on) => ["dropzone", "hero-drop"].forEach((id) => $(id).classList.toggle("over", on));
  addEventListener("dragover", (event) => { event.preventDefault(); dragging(true); });
  addEventListener("dragleave", (event) => { if (!event.relatedTarget) dragging(false); });
  addEventListener("drop", (event) => {
    event.preventDefault();
    dragging(false);
    upload(event.dataTransfer.files);
  });

  $("new-chat").addEventListener("click", newChat);
  $("new-project").addEventListener("click", newProject);
  $("rename-project").addEventListener("click", renameProject);
  $("delete-project").addEventListener("click", deleteProject);
  $("project").addEventListener("change", (event) => load({ project: event.target.value }).catch(report));
  $("tab-sources").addEventListener("click", () => showTab("sources"));
  $("tab-chats").addEventListener("click", () => showTab("chats"));
  $("export-chat").addEventListener("click", exportChat);
  $("open-sidebar").addEventListener("click", () => { showTab("sources"); sidebar(true); });
  $("open-chats").addEventListener("click", () => { showTab("chats"); sidebar(true); });
  $("attach").addEventListener("click", () => $("file-input").click());
  $("hero-link").addEventListener("click", () => {
    showTab("sources");
    sidebar(true);
    setTimeout(() => $("url-input").focus(), 300);
  });
  // labels that open the file picker must also work from the keyboard
  for (const label of document.querySelectorAll('label[for="file-input"][tabindex]')) {
    label.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); $("file-input").click(); }
    });
  }
  document.querySelectorAll("[data-click]").forEach((button) =>
    button.addEventListener("click", () => { sidebar(false); $(button.dataset.click).click(); }));
  $("close-sidebar").addEventListener("click", () => sidebar(false));
  $("backdrop").addEventListener("click", () => sidebar(false));
  addEventListener("keydown", (event) => {
    if (event.key === "Escape") sidebar(false);
    if ((event.ctrlKey || event.metaKey) && event.key === "k") { event.preventDefault(); question.focus(); }
  });

  // ── Start ────────────────────────────────────────────────────────────────
  const start = new URLSearchParams(location.search);
  load({ project: start.get("project"), chat: start.get("chat") })
    .then((data) => {
      if (!data.llm_configured) toast("The server has no AI API key yet, so questions will fail.", "error");
    })
    .catch(() => toast("Could not reach the server. Reload to try again.", "error"));
})();
