(function () {
  "use strict";

  var THREAD_KEY = "nishinmoto.thread";
  var DEFAULT_MODEL = "gemini-3.7-flash";
  var DEMO_NOTICE = "Demo mode — no API key configured on the server. Set GEMINI_API_KEY and restart.";
  var threadEl = document.getElementById("thread");
  var templateWelcome = document.getElementById("tpl-welcome");
  var templateMessage = document.getElementById("tpl-msg");
  var notice = document.getElementById("notice");
  var form = document.getElementById("composer");
  var input = document.getElementById("input");
  var send = document.getElementById("send");
  var turnCount = document.getElementById("turn-count");
  var clearChat = document.getElementById("clear-chat");
  var settings = document.getElementById("settings");
  var settingsOpen = document.getElementById("settings-open");
  var settingsForm = document.getElementById("settings-form");
  var endpointInput = document.getElementById("endpoint");
  var modelInput = document.getElementById("model");
  var conversation = [];
  var sending = false;
  var healthState = { configured: false, model: DEFAULT_MODEL };
  var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  var scrollFrame = 0;

  function readStorage(key, fallback) {
    try {
      var value = localStorage.getItem(key);
      return value === null ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function writeStorage(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (error) {
      showNotice("This browser could not save the conversation locally.");
    }
  }

  function removeStorage(key) {
    try {
      localStorage.removeItem(key);
    } catch (error) {
      showNotice("This browser could not clear the local conversation.");
    }
  }

  function loadThread() {
    var saved = readStorage(THREAD_KEY, "[]");
    try {
      var parsed = JSON.parse(saved);
      return Array.isArray(parsed) ? parsed.filter(function (message) {
        return message && (message.role === "user" || message.role === "assistant") &&
          typeof message.content === "string";
      }) : [];
    } catch (error) {
      return [];
    }
  }

  function persistThread() {
    writeStorage(THREAD_KEY, JSON.stringify(conversation.map(function (message) {
      return { role: message.role, content: message.content };
    })));
  }

  function showNotice(message) {
    notice.textContent = message;
    notice.hidden = !message;
    if (message && conversation.length) {
      window.requestAnimationFrame(function () {
        scrollLatest(threadEl.lastElementChild);
      });
    }
  }

  function updateTurnCount() {
    var turns = conversation.filter(function (message) {
      return message.role === "user";
    }).length;
    var padded = String(turns).padStart(2, "0");
    turnCount.textContent = padded + " / " + padded;
  }

  function appendInlineText(parent, text) {
    var pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    var lastIndex = 0;
    var match;
    while ((match = pattern.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      var token = match[0];
      if (token.slice(0, 2) === "**") {
        var strong = document.createElement("strong");
        strong.textContent = token.slice(2, -2);
        parent.appendChild(strong);
      } else {
        var code = document.createElement("code");
        code.textContent = token.slice(1, -1);
        parent.appendChild(code);
      }
      lastIndex = pattern.lastIndex;
    }
    if (lastIndex < text.length) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
  }

  function renderText(container, text) {
    container.replaceChildren();
    text.split(/\n\s*\n/).forEach(function (paragraphText) {
      var paragraph = document.createElement("p");
      paragraphText.split("\n").forEach(function (line, index) {
        if (index > 0) paragraph.appendChild(document.createElement("br"));
        appendInlineText(paragraph, line);
      });
      container.appendChild(paragraph);
    });
  }

  function makeUserAvatar() {
    var avatar = document.createElement("div");
    avatar.className = "msg-avatar user-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = "YOU";
    return avatar;
  }

  function messageElement(message) {
    var fragment = templateMessage.content.cloneNode(true);
    var article = fragment.querySelector(".msg");
    var avatar = fragment.querySelector(".msg-avatar");
    var who = fragment.querySelector(".who");
    var text = fragment.querySelector(".msg-text");
    article.classList.add(message.role === "user" ? "msg-user" : "msg-ai");
    who.textContent = message.role === "user" ? "You" : "Nishinmoto AI";
    if (message.role === "user") avatar.replaceWith(makeUserAvatar());
    renderText(text, message.content);
    return fragment;
  }

  function typingElement() {
    var fragment = templateMessage.content.cloneNode(true);
    var article = fragment.querySelector(".msg");
    article.classList.add("msg-ai", "typing");
    fragment.querySelector(".who").textContent = "Nishinmoto AI";
    fragment.querySelector(".msg-text").textContent = "…thinking";
    return fragment;
  }

  function bindStarters() {
    threadEl.querySelectorAll(".starter").forEach(function (button) {
      button.addEventListener("click", function () {
        input.value = button.getAttribute("data-prompt") || "";
        resizeInput();
        submitMessage();
      });
    });
  }

  function renderThread() {
    threadEl.replaceChildren();
    if (conversation.length === 0) {
      threadEl.appendChild(templateWelcome.content.cloneNode(true));
      bindStarters();
    } else {
      conversation.forEach(function (message) {
        threadEl.appendChild(messageElement(message));
      });
    }
    updateTurnCount();
  }

  function resizeInput() {
    input.style.height = "auto";
    var maxHeight = Math.floor(window.innerHeight * 0.4);
    input.style.height = Math.min(input.scrollHeight, maxHeight) + "px";
    input.style.overflowY = input.scrollHeight > maxHeight ? "auto" : "hidden";
  }

  function setSending(value) {
    sending = value;
    send.disabled = value;
    send.setAttribute("aria-busy", value ? "true" : "false");
  }

  function scrollLatest(element) {
    if (!element) return;
    var composer = document.querySelector(".composer");
    var elementRect = element.getBoundingClientRect();
    var composerTop = composer ? composer.getBoundingClientRect().top : window.innerHeight;
    if (elementRect.top >= 0 && elementRect.bottom <= composerTop - 16) return;
    if (scrollFrame) window.cancelAnimationFrame(scrollFrame);
    scrollFrame = window.requestAnimationFrame(function () {
      scrollFrame = 0;
      element.scrollIntoView({
        behavior: reducedMotion.matches ? "auto" : "smooth",
        block: "center"
      });
    });
  }

  function addTyping() {
    threadEl.appendChild(typingElement());
    scrollLatest(threadEl.lastElementChild);
  }

  function removeTyping() {
    var current = threadEl.querySelector(".typing");
    if (current) current.remove();
  }

  function appendAssistantBubble() {
    var fragment = messageElement({ role: "assistant", content: "" });
    var article = fragment.querySelector(".msg");
    article.dataset.draft = "true";
    threadEl.appendChild(fragment);
    scrollLatest(article);
    return threadEl.lastElementChild.querySelector(".msg-text");
  }

  function removeDraft() {
    var draft = threadEl.querySelector("[data-draft='true']");
    if (draft) draft.remove();
  }

  function demoReply(prompt) {
    var lower = prompt.toLowerCase();
    if (/(siapa yang buat kamu|siapa yang membuat kamu|siapa yang mencipta kamu|siapa pencipta kamu|siapa pembangun kamu|siapa buat kamu|who made you|who created you|who built you)/.test(lower.replace(/[?!.]/g, ""))) {
      return "Saya dibuat oleh Nishinmoto.";
    }
    if (/(plan|organise|organize|jadual|schedule|putting off|mula|start|rancang)/.test(lower)) {
      return "Mari ringankan dahulu: pilih satu hasil kecil, namakan langkah pertama selama 10 minit, kemudian beri ruang masa yang lembut untuknya.\n\nMulakan dengan langkah yang akan membuat esok terasa sedikit lebih mudah.";
    }
    if (/(explain|what is|how does|terangkan|maksud|jelaskan)/.test(lower)) {
      return "Cara mudah untuk mendekatinya ialah memisahkan idea kepada tiga bahagian: apa maksudnya, mengapa ia penting, dan satu contoh.\n\nBeritahu saya topik khusus itu dan kita boleh menguraikannya tanpa jargon.";
    }
    if (/(rewrite|clearer|note|tulis|kemaskan|polish|jelas)/.test(lower)) {
      return "Tampalkan nota kasar itu di sini dan saya akan kekalkan maksudnya sambil menjadikan bentuknya lebih jelas.\n\nSaya boleh menjadikannya lebih mesra, terus, atau ringkas — ikut yang paling sesuai.";
    }
    if (/(hello|hi|hey|hai|salam|good morning|good evening)/.test(lower)) {
      return "Hello. Saya di sini bersama anda.\n\nApakah fikiran yang terus meminta perhatian anda hari ini?";
    }
    return "Saya di sini bersama anda. Kita boleh mengambilnya satu bahagian pada satu masa.\n\nApa yang paling berguna sekarang: membuat rancangan, memahami sesuatu, atau mencari kata-kata yang lebih jelas?";
  }

  function delay(milliseconds) {
    return new Promise(function (resolve) { window.setTimeout(resolve, milliseconds); });
  }

  async function streamDemo(reply, textContainer) {
    var words = reply.split(/(\s+)/);
    var output = "";
    for (var index = 0; index < words.length; index += 1) {
      output += words[index];
      removeTyping();
      renderText(textContainer, output);
      scrollLatest(textContainer.closest(".msg"));
      await delay(28);
    }
    return output;
  }

  async function streamApi(messages, textContainer) {
    var response;
    try {
      response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: messages.slice(-20) })
      });
    } catch (error) {
      throw new Error("The server could not be reached. Check that it is running and try again.");
    }
    if (!response.ok) {
      var responseText = "";
      try { responseText = await response.text(); } catch (error) { responseText = ""; }
      var parsedError = null;
      try {
        parsedError = JSON.parse(responseText);
      } catch (error) {
        parsedError = null;
      }
      if (parsedError && typeof parsedError.detail === "string" && parsedError.detail.trim()) {
        throw new Error(parsedError.detail);
      }
      throw new Error("The server could not complete the request.");
    }
    if (!response.body) throw new Error("The server returned no readable stream.");
    var reader = response.body.getReader();
    var decoder = new TextDecoder();
    var buffer = "";
    var output = "";
    var done = false;
    while (!done) {
      var chunk = await reader.read();
      done = chunk.done;
      buffer += decoder.decode(chunk.value || new Uint8Array(), { stream: !done });
      var lines = buffer.split(/\r?\n/);
      buffer = lines.pop() || "";
      for (var index = 0; index < lines.length; index += 1) {
        if (!lines[index].startsWith("data:")) continue;
        var data = lines[index].slice(5).trim();
        if (!data) continue;
        var parsed;
        try { parsed = JSON.parse(data); } catch (error) { continue; }
        if (parsed.error) throw new Error(parsed.error);
        var token = parsed.choices && parsed.choices[0] && parsed.choices[0].delta &&
          parsed.choices[0].delta.content;
        if (typeof token === "string") {
          output += token;
          removeTyping();
          renderText(textContainer, output);
          scrollLatest(textContainer.closest(".msg"));
        }
      }
    }
    return output;
  }

  async function loadHealth() {
    try {
      var response = await fetch("/api/health");
      if (!response.ok) throw new Error("health");
      var data = await response.json();
      healthState = {
        configured: data.configured === true,
        model: data.model || DEFAULT_MODEL
      };
    } catch (error) {
      healthState = { configured: false, model: DEFAULT_MODEL };
    }
    modelInput.value = healthState.model;
    if (!healthState.configured) showNotice(DEMO_NOTICE);
  }

  var healthPromise = loadHealth();

  async function submitMessage() {
    if (sending) return;
    var content = input.value.trim();
    if (!content) return;
    input.value = "";
    resizeInput();
    showNotice("");
    conversation.push({ role: "user", content: content });
    persistThread();
    renderThread();
    setSending(true);
    addTyping();
    var assistantText = "";
    try {
      await healthPromise;
      var bubble = appendAssistantBubble();
      if (healthState.configured) {
        assistantText = await streamApi(conversation, bubble);
      } else {
        showNotice(DEMO_NOTICE);
        assistantText = await streamDemo(demoReply(content), bubble);
      }
      if (!assistantText) throw new Error("The model returned an empty reply.");
      var draft = threadEl.querySelector("[data-draft='true']");
      if (draft) delete draft.dataset.draft;
      conversation.push({ role: "assistant", content: assistantText });
      persistThread();
      updateTurnCount();
    } catch (error) {
      removeTyping();
      removeDraft();
      showNotice(error && error.message ? error.message : "Something went wrong while getting a reply.");
    } finally {
      setSending(false);
      input.focus();
    }
  }

  function openSettings() {
    endpointInput.value = "/api/chat";
    modelInput.value = healthState.model;
    settings.showModal();
  }

  settingsOpen.addEventListener("click", openSettings);
  settings.addEventListener("click", function (event) {
    if (event.target === settings) settings.close();
  });
  settingsForm.addEventListener("submit", function (event) {
    event.preventDefault();
    settings.close();
    showNotice("Connection details are managed by the local server.");
  });
  clearChat.addEventListener("click", function () {
    if (sending) return;
    conversation = [];
    removeStorage(THREAD_KEY);
    renderThread();
    showNotice("The conversation has been cleared.");
  });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    submitMessage();
  });
  input.addEventListener("input", resizeInput);
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submitMessage();
    }
  });

  conversation = loadThread();
  renderThread();
  resizeInput();
})();
