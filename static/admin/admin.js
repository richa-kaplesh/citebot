/*
 * CiteBot admin dashboard. Plain JavaScript, no build step.
 *
 * Login keeps {botId, adminKey} in sessionStorage (cleared on logout or when
 * the tab closes). Every API call sends the key in the X-Admin-Key header.
 * Tabs: Documents (upload/list/delete), Branding (+ live widget preview),
 * Embed (snippet + copy), Stats (unanswered questions).
 */
(function () {
  "use strict";

  var SESSION_KEY = "citebot-admin";
  var POLL_MS = 2000;
  var state = { botId: null, adminKey: null, bot: null, pollTimer: null, preview: null };

  function $(id) { return document.getElementById(id); }

  function el(tag, text, className) {
    var node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function showMessage(id, text, isError) {
    var node = $(id);
    node.textContent = text || "";
    node.className = isError ? "error-text" : "muted";
  }

  // ---------- session + API ----------

  function loadSession() {
    try { return JSON.parse(sessionStorage.getItem(SESSION_KEY)); } catch (e) { return null; }
  }

  function saveSession(botId, adminKey) {
    try { sessionStorage.setItem(SESSION_KEY, JSON.stringify({ botId: botId, adminKey: adminKey })); } catch (e) {}
  }

  /** Call the admin API. Throws an Error with a readable message on failure. */
  function api(path, options) {
    options = options || {};
    options.headers = Object.assign({ "X-Admin-Key": state.adminKey }, options.headers || {});
    return fetch("/api/admin/bots/" + encodeURIComponent(state.botId) + path, options).then(function (response) {
      if (response.status === 401) { logout("Your session is no longer valid. Please sign in again."); throw new Error("Unauthorized"); }
      if (response.status === 204) return null;
      return response.json().then(function (body) {
        if (!response.ok) throw new Error(readableError(body));
        return body;
      });
    });
  }

  function readableError(body) {
    if (!body || !body.detail) return "Something went wrong.";
    if (typeof body.detail === "string") return body.detail;
    return body.detail.map(function (item) { return item.msg.replace(/^Value error, /, ""); }).join("; ");
  }

  // ---------- login / logout ----------

  function login(botId, adminKey) {
    state.botId = botId;
    state.adminKey = adminKey;
    return api("").then(function (bot) {
      saveSession(botId, adminKey);
      state.bot = bot;
      $("login-view").hidden = true;
      $("app-view").hidden = false;
      renderBotHeader();
      selectTab("documents");
    });
  }

  function logout(message) {
    try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {}
    clearTimeout(state.pollTimer);
    if (state.preview) { state.preview.destroy(); state.preview = null; }
    state = { botId: null, adminKey: null, bot: null, pollTimer: null, preview: null };
    $("app-view").hidden = true;
    $("login-view").hidden = false;
    $("login-admin-key").value = "";
    $("login-error").hidden = !message;
    $("login-error").textContent = message || "";
  }

  $("login-form").addEventListener("submit", function (event) {
    event.preventDefault();
    login($("login-bot-id").value.trim(), $("login-admin-key").value.trim()).catch(function () {
      $("login-error").hidden = false;
      $("login-error").textContent = "Bot ID or admin key is incorrect.";
    });
  });
  $("logout").addEventListener("click", function () { logout(); });

  function renderBotHeader() {
    $("bot-name").textContent = state.bot.name;
    $("brand-dot").style.background = state.bot.brand_color;
    $("max-mb").textContent = state.bot.max_upload_mb;
  }

  // ---------- tabs ----------

  function selectTab(name) {
    document.querySelectorAll("[role=tab]").forEach(function (tab) {
      var active = tab.dataset.tab === name;
      tab.setAttribute("aria-selected", String(active));
      $("tab-" + tab.dataset.tab).hidden = !active;
    });
    if (name === "documents") loadDocuments();
    if (name === "branding") showBranding();
    if (name === "embed") showEmbed();
    if (name === "stats") loadStats();
  }

  document.querySelectorAll("[role=tab]").forEach(function (tab) {
    tab.addEventListener("click", function () { selectTab(tab.dataset.tab); });
  });

  // ---------- documents ----------

  function loadDocuments() {
    clearTimeout(state.pollTimer);
    return api("/documents").then(function (documents) {
      renderDocuments(documents);
      var processing = documents.some(function (d) { return d.status === "processing"; });
      if (processing && !$("tab-documents").hidden) state.pollTimer = setTimeout(loadDocuments, POLL_MS);
      if (!processing && /Processing…$/.test($("upload-message").textContent)) showMessage("upload-message", "All files processed.");
    }).catch(function (error) { showMessage("upload-message", error.message, true); });
  }

  function renderDocuments(documents) {
    var body = $("documents-body");
    body.textContent = "";
    $("documents-empty").hidden = documents.length > 0;
    documents.forEach(function (doc) {
      var row = document.createElement("tr");
      row.appendChild(el("td", doc.filename));
      var badge = el("span", doc.status, "badge " + doc.status);
      if (doc.status === "failed") badge.title = doc.error || "Unknown error";
      var statusCell = el("td");
      statusCell.appendChild(badge);
      row.appendChild(statusCell);
      row.appendChild(el("td", doc.status === "ready" ? doc.pages : "–"));
      row.appendChild(el("td", doc.status === "ready" ? doc.chunks : "–"));
      row.appendChild(el("td", new Date(doc.created_at).toLocaleString()));
      var actions = el("td");
      actions.appendChild(deleteButton(doc));
      row.appendChild(actions);
      body.appendChild(row);
    });
  }

  /** Two-step delete: the first click asks for confirmation, the second deletes. */
  function deleteButton(doc) {
    var button = el("button", "Delete", "danger");
    button.setAttribute("aria-label", "Delete " + doc.filename);
    var resetTimer = null;
    button.addEventListener("click", function () {
      if (!button.classList.contains("confirm")) {
        button.classList.add("confirm");
        button.textContent = "Click to confirm";
        resetTimer = setTimeout(function () { button.classList.remove("confirm"); button.textContent = "Delete"; }, 4000);
        return;
      }
      clearTimeout(resetTimer);
      button.disabled = true;
      api("/documents/" + encodeURIComponent(doc.id), { method: "DELETE" })
        .then(function () { showMessage("upload-message", "Deleted " + doc.filename + "."); loadDocuments(); })
        .catch(function (error) { showMessage("upload-message", error.message, true); button.disabled = false; });
    });
    return button;
  }

  function uploadFiles(fileList) {
    if (!fileList || !fileList.length) return;
    var form = new FormData();
    Array.prototype.forEach.call(fileList, function (file) { form.append("files", file); });
    showMessage("upload-message", "Uploading " + fileList.length + " file(s)…");
    api("/documents", { method: "POST", body: form })
      .then(function (docs) { showMessage("upload-message", "Uploaded " + docs.length + " file(s). Processing…"); loadDocuments(); })
      .catch(function (error) { showMessage("upload-message", error.message, true); });
  }

  var dropzone = $("dropzone");
  $("file-input").addEventListener("change", function (event) { uploadFiles(event.target.files); event.target.value = ""; });
  dropzone.addEventListener("keydown", function (event) {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); $("file-input").click(); }
  });
  ["dragenter", "dragover"].forEach(function (type) {
    dropzone.addEventListener(type, function (event) { event.preventDefault(); dropzone.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (type) {
    dropzone.addEventListener(type, function (event) { event.preventDefault(); dropzone.classList.remove("over"); });
  });
  dropzone.addEventListener("drop", function (event) { uploadFiles(event.dataTransfer.files); });

  // ---------- branding + live preview ----------

  var brandingForm = $("branding-form");
  var previewTimer = null;

  function showBranding() {
    var bot = state.bot;
    brandingForm.name.value = bot.name;
    brandingForm.brand_color.value = bot.brand_color;
    brandingForm.logo_url.value = bot.logo_url || "";
    brandingForm.welcome_message.value = bot.welcome_message;
    brandingForm.allowed_origins.value = bot.allowed_origins.join("\n");
    $("color-value").textContent = bot.brand_color;
    showMessage("branding-message", "");
    if (!state.preview) {
      state.preview = window.CiteBot.mount({
        botKey: bot.public_key,
        apiBase: location.origin,
        container: $("preview-frame"),
        config: formConfig(),
        persist: false
      });
    } else {
      state.preview.applyConfig(formConfig());
    }
  }

  function formConfig() {
    return {
      name: brandingForm.name.value.trim() || "Chat",
      brand_color: brandingForm.brand_color.value,
      logo_url: brandingForm.logo_url.value.trim() || null,
      welcome_message: brandingForm.welcome_message.value.trim()
    };
  }

  brandingForm.addEventListener("input", function () {
    $("color-value").textContent = brandingForm.brand_color.value;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(function () { if (state.preview) state.preview.applyConfig(formConfig()); }, 250);
  });

  brandingForm.addEventListener("submit", function (event) {
    event.preventDefault();
    var changes = formConfig();
    changes.allowed_origins = brandingForm.allowed_origins.value.split("\n")
      .map(function (line) { return line.trim(); })
      .filter(Boolean);
    api("", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) })
      .then(function (bot) {
        state.bot = Object.assign(state.bot, bot);
        renderBotHeader();
        brandingForm.allowed_origins.value = bot.allowed_origins.join("\n");
        showMessage("branding-message", "Saved.");
      })
      .catch(function (error) { showMessage("branding-message", error.message, true); });
  });

  // ---------- embed ----------

  function showEmbed() {
    $("embed-snippet").textContent = state.bot.embed_snippet;
    showMessage("copy-message", "");
  }

  $("copy-snippet").addEventListener("click", function () {
    var text = state.bot.embed_snippet;
    var done = function () { showMessage("copy-message", "Copied to clipboard."); };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, fallbackCopy);
    } else {
      fallbackCopy();
    }
    function fallbackCopy() {
      var area = el("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy"); done(); } catch (e) { showMessage("copy-message", "Select the text and copy it manually.", true); }
      area.remove();
    }
  });

  // ---------- stats ----------

  function loadStats() {
    api("/stats").then(function (stats) {
      $("stat-total").textContent = stats.total_chats;
      $("stat-answered").textContent = stats.answered_percent + "%";
      var list = $("unanswered-list");
      list.textContent = "";
      if (!stats.recent_unanswered.length) {
        var empty = stats.total_chats ? "Nothing yet. Every question so far was answered from your documents." : "No questions yet.";
        list.appendChild(el("li", empty, "muted"));
      }
      stats.recent_unanswered.forEach(function (item) {
        var li = el("li");
        li.appendChild(el("span", item.question));
        li.appendChild(el("span", new Date(item.created_at).toLocaleString(), "muted"));
        list.appendChild(li);
      });
    });
  }

  // ---------- start ----------

  var saved = loadSession();
  if (saved && saved.botId && saved.adminKey) {
    login(saved.botId, saved.adminKey).catch(function () { logout(); });
  } else {
    logout();
  }
})();
