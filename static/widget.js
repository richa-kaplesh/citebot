/*
 * CiteBot embeddable chat widget. Plain JavaScript, no dependencies.
 *
 * Usage on any website:
 *   <script src="https://YOUR-DOMAIN/widget.js" data-bot-key="pk_xxx" defer></script>
 * Optional: data-api-base="https://api.example.com" (defaults to the script's own origin).
 *
 * The widget renders inside a Shadow DOM so the host page's CSS can't break it
 * and its CSS can't leak out. It also exposes window.CiteBot.mount(options) so
 * our own pages (admin preview, demo landing page) can mount it inline:
 *   CiteBot.mount({ botKey, apiBase, container, config, persist })
 */
(function () {
  "use strict";
  if (window.CiteBot) return; // loaded twice: keep the first copy

  var FOOTER_TEXT = "Answers cite their sources";
  var MAX_HISTORY = 8;
  var ERRORS = {
    network: "I can't reach the assistant right now. Please check your connection and try again.",
    403: "This chat isn't enabled for this website.",
    429: "You're sending messages a little too fast. Please wait a moment and try again.",
    503: "The assistant is busy right now. Please try again in a minute.",
    other: "Sorry, something went wrong. Please try again."
  };

  var CSS = [
    ":host{all:initial}","[hidden]{display:none!important}",
    "*{box-sizing:border-box;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}",
    ".bubble{position:fixed;right:20px;bottom:20px;width:60px;height:60px;border-radius:50%;border:0;cursor:pointer;",
    "background:var(--brand);color:#fff;box-shadow:0 6px 20px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center;z-index:2147483646}",
    ".bubble svg{width:28px;height:28px}",
    ".panel{position:fixed;right:20px;bottom:92px;width:360px;height:520px;max-height:calc(100vh - 110px);background:#fff;color:#1f2937;",
    "border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.25);display:flex;flex-direction:column;overflow:hidden;z-index:2147483647;font-size:14px;line-height:1.45}",
        ".inline{height:100%}.inline .panel{position:relative;right:auto;bottom:auto;width:100%;height:100%;max-height:none;z-index:auto;box-shadow:0 4px 24px rgba(0,0,0,.12)}",
    ".header{background:var(--brand);color:#fff;padding:12px 14px;display:flex;align-items:center;gap:10px}",
    ".header img{width:28px;height:28px;border-radius:50%;object-fit:cover;background:#fff}",
    ".title{flex:1;font-weight:600;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".close{background:transparent;border:0;color:#fff;font-size:22px;line-height:1;cursor:pointer;padding:2px 6px;border-radius:6px}",
    ".close:hover,.close:focus-visible{background:rgba(255,255,255,.2)}",
    ".messages{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px;background:#f9fafb}",
    ".msg{max-width:85%;padding:9px 12px;border-radius:12px;white-space:pre-wrap;word-wrap:break-word}",
    ".bot{align-self:flex-start;background:#fff;border:1px solid #e5e7eb;border-bottom-left-radius:4px}",
    ".user{align-self:flex-end;background:var(--brand);color:#fff;border-bottom-right-radius:4px}",
    ".unanswered{background:#f3f4f6;color:#6b7280;font-style:italic;border-style:dashed}",
    ".error{background:#fef2f2;color:#991b1b;border-color:#fecaca}",
    "sup{line-height:0}",
    ".ref{border:0;background:#eef2ff;color:var(--brand);font-size:10px;font-weight:700;border-radius:8px;padding:1px 5px;margin-left:1px;cursor:pointer;vertical-align:super}",
    ".sources{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;white-space:normal}",
    ".source{border:1px solid #e5e7eb;background:#f9fafb;color:#374151;border-radius:999px;padding:3px 9px;font-size:12px;cursor:pointer;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
    ".source[aria-expanded=true]{border-color:var(--brand);background:#fff}",
    ".snippet{flex-basis:100%;margin:0;font-size:12px;color:#4b5563;background:#f3f4f6;border-left:3px solid var(--brand);padding:6px 8px;border-radius:4px;font-style:normal}",
    ".typing{display:flex;gap:4px;padding:12px}",
    ".typing span{width:7px;height:7px;border-radius:50%;background:#9ca3af;animation:blink 1.2s infinite}",
    ".typing span:nth-child(2){animation-delay:.2s}.typing span:nth-child(3){animation-delay:.4s}",
    "@keyframes blink{0%,80%,100%{opacity:.3}40%{opacity:1}}",
    "form{display:flex;gap:8px;padding:10px;border-top:1px solid #e5e7eb;background:#fff}",
    "textarea{flex:1;resize:none;border:1px solid #d1d5db;border-radius:10px;padding:8px 10px;font-size:14px;max-height:100px;outline:none;color:#111827;background:#fff}",
    "textarea:focus{border-color:var(--brand)}",
    ".send{border:0;background:var(--brand);color:#fff;border-radius:10px;padding:0 14px;cursor:pointer;font-weight:600}",
    ".send:disabled{opacity:.5;cursor:default}",
    ".footer{font-size:11px;color:#9ca3af;text-align:center;padding:0 0 8px;background:#fff}",
    "@media (max-width:480px){.floating .panel{right:0;bottom:0;width:100vw;height:100%;max-height:none;border-radius:0}}"
  ].join("");

  var CHAT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">' +
    '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function storageGet(key) {
    try { return JSON.parse(window.sessionStorage.getItem(key)); } catch (e) { return null; }
  }
  function storageSet(key, value) {
    try { window.sessionStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage blocked */ }
  }

  function Widget(options) {
    this.botKey = options.botKey;
    this.apiBase = (options.apiBase || "").replace(/\/$/, "");
    this.inline = !!options.container;
    this.persist = options.persist !== false;
    this.storageKey = "citebot:" + this.botKey;
    this.messages = (this.persist && storageGet(this.storageKey)) || [];
    this.busy = false;
    this.build(options.container);
    if (options.config) this.applyConfig(options.config);
    else this.loadConfig();
  }

  Widget.prototype.build = function (container) {
    this.host = el("div");
    this.host.setAttribute("data-citebot", "");
    // Inline !important styles beat any host-page rule that targets our <div>.
    this.host.style.cssText = "all:initial !important;" +
      (this.inline ? "display:block !important;width:100% !important;height:100% !important" : "");
    var root = this.host.attachShadow({ mode: "open" });
    var style = el("style");
    style.textContent = CSS;
    var wrap = el("div", this.inline ? "inline" : "floating");
    root.appendChild(style);
    root.appendChild(wrap);

    if (!this.inline) {
      this.bubble = el("button", "bubble");
      this.bubble.type = "button";
      this.bubble.setAttribute("aria-label", "Open chat");
      this.bubble.innerHTML = CHAT_ICON;
      this.bubble.addEventListener("click", this.toggle.bind(this));
      wrap.appendChild(this.bubble);
    }

    this.panel = el("div", "panel");
    this.panel.setAttribute("role", "dialog");
    this.panel.setAttribute("aria-label", "Chat");
    if (!this.inline) this.panel.hidden = true;

    var header = el("div", "header");
    this.logo = el("img");
    this.logo.alt = "";
    this.logo.hidden = true;
    this.title = el("div", "title", "Chat");
    header.appendChild(this.logo);
    header.appendChild(this.title);
    if (!this.inline) {
      var close = el("button", "close", "×");
      close.type = "button";
      close.setAttribute("aria-label", "Close chat");
      close.addEventListener("click", this.close.bind(this));
      header.appendChild(close);
    }

    this.list = el("div", "messages");
    this.list.setAttribute("role", "log");
    this.list.setAttribute("aria-live", "polite");

    var form = el("form");
    this.input = el("textarea");
    this.input.rows = 1;
    this.input.placeholder = "Ask a question…";
    this.input.maxLength = 1000;
    this.input.setAttribute("aria-label", "Your question");
    this.sendButton = el("button", "send", "Send");
    this.sendButton.type = "submit";
    this.sendButton.setAttribute("aria-label", "Send message");
    form.appendChild(this.input);
    form.appendChild(this.sendButton);

    var self = this;
    form.addEventListener("submit", function (event) { event.preventDefault(); self.send(); });
    this.input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); self.send(); }
    });
    this.panel.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !self.inline) self.close();
    });

    this.panel.appendChild(header);
    this.panel.appendChild(this.list);
    this.panel.appendChild(form);
    this.panel.appendChild(el("div", "footer", FOOTER_TEXT));
    wrap.appendChild(this.panel);
    (container || document.body).appendChild(this.host);
  };

  Widget.prototype.loadConfig = function () {
    var self = this;
    fetch(this.apiBase + "/api/widget/config?key=" + encodeURIComponent(this.botKey))
      .then(function (response) { if (!response.ok) throw new Error(response.status); return response.json(); })
      .then(function (config) { self.applyConfig(config); })
      .catch(function () {
        self.applyConfig({ name: "Chat", brand_color: "#4F46E5", welcome_message: "" });
        self.addBubbleError(ERRORS.network);
      });
  };

  Widget.prototype.applyConfig = function (config) {
    this.config = config;
    this.host.style.setProperty("--brand", config.brand_color || "#4F46E5");
    this.title.textContent = config.name || "Chat";
    if (config.logo_url) { this.logo.src = config.logo_url; this.logo.hidden = false; }
    else { this.logo.removeAttribute("src"); this.logo.hidden = true; }
    this.renderAll();
  };

  Widget.prototype.renderAll = function () {
    this.list.textContent = "";
    if (this.config && this.config.welcome_message) {
      this.list.appendChild(el("div", "msg bot", this.config.welcome_message));
    }
    for (var i = 0; i < this.messages.length; i++) this.renderMessage(this.messages[i]);
    this.scrollDown();
  };

  Widget.prototype.renderMessage = function (message) {
    if (message.role === "user") {
      this.list.appendChild(el("div", "msg user", message.content));
      return;
    }
    var node = el("div", "msg bot" + (message.answered === false ? " unanswered" : ""));
    var citations = message.citations || [];
    var sourceButtons = {};
    var sources = citations.length ? el("div", "sources") : null;

    citations.forEach(function (citation) {
      var chip = el("button", "source", "📄 " + citation.filename + " · p." + citation.page);
      chip.type = "button";
      chip.title = citation.filename + ", page " + citation.page;
      chip.setAttribute("aria-expanded", "false");
      var snippet = el("blockquote", "snippet", citation.snippet + "…");
      snippet.hidden = true;
      chip.addEventListener("click", function () {
        var open = snippet.hidden;
        snippet.hidden = !open;
        chip.setAttribute("aria-expanded", String(open));
      });
      sources.appendChild(chip);
      sources.appendChild(snippet);
      sourceButtons[citation.n] = chip;
    });

    // Split the answer on [n] markers: text stays text, markers become clickable chips.
    var text = String(message.content).replace(/\*\*(.+?)\*\*/g, "$1");
    var parts = text.split(/\[(\d+)\]/);
    for (var i = 0; i < parts.length; i++) {
      if (i % 2 === 0) {
        // Drop the space before a marker so "year [1]." renders as "year¹."
        var piece = i + 1 < parts.length ? parts[i].replace(/\s+$/, "") : parts[i];
        node.appendChild(document.createTextNode(piece));
        continue;
      }
      var chip = sourceButtons[parts[i]];
      if (!chip) continue;
      var ref = el("button", "ref", parts[i]);
      ref.type = "button";
      ref.setAttribute("aria-label", "Show source " + parts[i]);
      ref.addEventListener("click", (function (target) {
        return function () { if (target.getAttribute("aria-expanded") !== "true") target.click(); target.focus(); };
      })(chip));
      var sup = el("sup");
      sup.appendChild(ref);
      node.appendChild(sup);
    }
    if (sources) node.appendChild(sources);
    this.list.appendChild(node);
  };

  Widget.prototype.addBubbleError = function (text) {
    this.list.appendChild(el("div", "msg bot error", text));
    this.scrollDown();
  };

  Widget.prototype.scrollDown = function () {
    this.list.scrollTop = this.list.scrollHeight;
  };

  Widget.prototype.setBusy = function (busy) {
    this.busy = busy;
    this.sendButton.disabled = busy;
    if (busy) {
      this.typing = el("div", "msg bot typing");
      this.typing.setAttribute("aria-label", "Assistant is typing");
      this.typing.innerHTML = "<span></span><span></span><span></span>";
      this.list.appendChild(this.typing);
      this.scrollDown();
    } else if (this.typing) {
      this.typing.remove();
      this.typing = null;
    }
  };

  Widget.prototype.save = function () {
    if (this.persist) storageSet(this.storageKey, this.messages.slice(-30));
  };

  Widget.prototype.send = function (presetText) {
    var text = (presetText != null ? presetText : this.input.value).trim();
    if (!text || this.busy) return;
    this.input.value = "";
    var history = this.messages.slice(-MAX_HISTORY).map(function (m) { return { role: m.role, content: m.content }; });
    var userMessage = { role: "user", content: text };
    this.messages.push(userMessage);
    this.renderMessage(userMessage);
    this.save();
    this.setBusy(true);

    var self = this;
    fetch(this.apiBase + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ public_key: this.botKey, message: text, history: history })
    })
      .then(function (response) {
        if (response.ok) return response.json();
        var error = new Error("http");
        error.status = response.status;
        throw error;
      })
      .then(function (data) {
        self.setBusy(false);
        var reply = { role: "assistant", content: data.answer, citations: data.citations, answered: data.answered };
        self.messages.push(reply);
        self.renderMessage(reply);
        self.save();
        self.scrollDown();
      })
      .catch(function (error) {
        self.setBusy(false);
        self.addBubbleError(ERRORS[error.status] || (error.status ? ERRORS.other : ERRORS.network));
      });
  };

  Widget.prototype.open = function () {
    this.panel.hidden = false;
    if (this.bubble) this.bubble.setAttribute("aria-label", "Close chat");
    this.scrollDown();
    this.input.focus();
  };

  Widget.prototype.close = function () {
    if (this.inline) return;
    this.panel.hidden = true;
    this.bubble.setAttribute("aria-label", "Open chat");
    this.bubble.focus();
  };

  Widget.prototype.toggle = function () {
    if (this.panel.hidden) this.open(); else this.close();
  };

  /** Open the panel and send a question (used by the demo page's suggestion chips). */
  Widget.prototype.ask = function (question) {
    this.open();
    this.send(question);
  };

  Widget.prototype.destroy = function () {
    this.host.remove();
  };

  var scriptTag = document.currentScript;
  var defaultApiBase = scriptTag && scriptTag.src ? new URL(scriptTag.src, location.href).origin : "";

  window.CiteBot = {
    mount: function (options) {
      if (!options || !options.botKey) throw new Error("CiteBot.mount needs a botKey");
      options.apiBase = options.apiBase || defaultApiBase;
      return new Widget(options);
    }
  };

  // Auto-mount from the embed snippet: <script src=".../widget.js" data-bot-key="pk_...">
  var botKey = scriptTag && scriptTag.getAttribute("data-bot-key");
  if (botKey) {
    var start = function () {
      window.CiteBot.instance = window.CiteBot.mount({
        botKey: botKey,
        apiBase: scriptTag.getAttribute("data-api-base") || defaultApiBase
      });
    };
    if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
  }
})();
