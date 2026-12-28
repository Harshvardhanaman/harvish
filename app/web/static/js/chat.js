(function () {
  // Light / Dark theme toggle with localStorage persistence.
  const themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const isDark = document.documentElement.classList.toggle("dark");
      try {
        localStorage.setItem("harvish-theme", isDark ? "dark" : "light");
      } catch (e) {}
    });
  }

  // Gemini-style collapsible sidebar (desktop slider + mobile off-canvas drawer).
  const sidebar = document.getElementById("app-sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");

  function isDesktop() {
    return window.innerWidth >= 1024;
  }

  function closeMobileSidebar() {
    if (!sidebar || !backdrop) return;
    sidebar.classList.remove("is-mobile-open");
    backdrop.classList.add("hidden");
  }

  function toggleSidebar() {
    if (!sidebar) return;
    if (isDesktop()) {
      sidebar.classList.toggle("is-desktop-collapsed");
    } else {
      const opening = !sidebar.classList.contains("is-mobile-open");
      sidebar.classList.toggle("is-mobile-open", opening);
      if (backdrop) backdrop.classList.toggle("hidden", !opening);
    }
  }

  document.querySelectorAll("[data-sidebar-toggle]").forEach((btn) => {
    btn.addEventListener("click", toggleSidebar);
  });
  if (backdrop) {
    backdrop.addEventListener("click", closeMobileSidebar);
  }

  // Model speed tier selector synced across header, composer, and localStorage.
  const modelSelect = document.getElementById("header-model-select");
  const modelTierInput = document.getElementById("chat-model-tier-input");

  try {
    const savedTier = localStorage.getItem("harvish-model-tier");
    if (savedTier && modelSelect && modelTierInput) {
      modelSelect.value = savedTier;
      modelTierInput.value = savedTier;
    }
  } catch (e) {}

  if (modelSelect && modelTierInput) {
    modelSelect.addEventListener("change", () => {
      modelTierInput.value = modelSelect.value;
      try {
        localStorage.setItem("harvish-model-tier", modelSelect.value);
      } catch (e) {}
    });
  }

  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const modeInput = document.getElementById("chat-mode-input");
  const convInput = document.getElementById("conversation-id-input");
  const messages = document.getElementById("chat-messages");
  const modeButtons = document.querySelectorAll("[data-mode-select]");

  function setMode(mode) {
    if (!modeInput) return;
    modeInput.value = mode;
    modeButtons.forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.modeSelect === mode);
    });
  }

  function resizeInput() {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 144) + "px";
  }

  function refreshSidebar() {
    const panel = document.getElementById("sidebar-panel");
    if (!panel || !window.htmx) return;
    const tab = panel.dataset.activeTab || "chats";
    const activeId = convInput ? convInput.value : "";
    const url = `/ui/sidebar?tab=${encodeURIComponent(tab)}&active_id=${encodeURIComponent(activeId)}`;
    window.htmx.ajax("GET", url, { target: "#sidebar-panel", swap: "outerHTML" });
  }

  modeButtons.forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.modeSelect));
  });

  document.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-starter-prompt]");
    if (chip && input && form) {
      if (chip.dataset.starterMode) {
        setMode(chip.dataset.starterMode);
      }
      input.value = chip.dataset.starterPrompt;
      resizeInput();
      form.requestSubmit();
      return;
    }

    const convBtn = event.target.closest("[data-load-conv]");
    if (convBtn) {
      document.querySelectorAll(".sidebar-item.is-selected").forEach((el) => {
        el.classList.remove("is-selected");
      });
      const row = convBtn.closest(".sidebar-item");
      if (row) row.classList.add("is-selected");
      closeMobileSidebar();
      return;
    }

    if (event.target.closest("[data-close-mobile-drawer]")) {
      closeMobileSidebar();
    }

    const deleteBtn = event.target.closest("[hx-post*='/ui/conversations/'][hx-post$='/delete']");
    if (deleteBtn && convInput && convInput.value) {
      const postUrl = deleteBtn.getAttribute("hx-post") || "";
      if (postUrl.includes(convInput.value)) {
        convInput.value = "";
      }
    }
  });

  if (input && form) {
    input.addEventListener("input", resizeInput);

    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        if (input.value.trim()) {
          form.requestSubmit();
        }
      }
    });

    form.addEventListener("htmx:beforeRequest", () => {
      const welcome = document.getElementById("welcome-state");
      if (welcome) welcome.remove();
      if (window.Harvish3D) window.Harvish3D.setState("thinking");
    });

    form.addEventListener("htmx:afterRequest", () => {
      if (window.Harvish3D) window.Harvish3D.setState("idle");
      input.value = "";
      resizeInput();
      input.focus();
      if (messages) {
        messages.scrollTop = messages.scrollHeight;
      }
    });
  }

  document.body.addEventListener("htmx:afterSwap", () => {
    const voiceOverlay = document.getElementById("voice-overlay");
    const voiceOpen = voiceOverlay && !voiceOverlay.classList.contains("hidden");
    if (!voiceOpen && document.getElementById("jarvis-core") && window.Harvish3D) {
      window.Harvish3D.mount("jarvis-core");
    }
    if (messages) {
      messages.scrollTop = messages.scrollHeight;
    }
  });

  document.body.addEventListener("harvish:sidebar-refresh", refreshSidebar);

  // Settings & Access Modal Controls.
  const settingsModal = document.getElementById("settings-modal");
  const closeSettingsBtn = document.getElementById("close-settings-modal");

  function toggleSettings(open) {
    if (!settingsModal) return;
    settingsModal.classList.toggle("hidden", !open);
    settingsModal.classList.toggle("flex", open);
    settingsModal.setAttribute("aria-hidden", open ? "false" : "true");
    if (open) closeMobileSidebar();
  }

  document.querySelectorAll("[data-open-settings]").forEach((btn) => {
    btn.addEventListener("click", () => toggleSettings(true));
  });
  if (closeSettingsBtn) closeSettingsBtn.addEventListener("click", () => toggleSettings(false));
  if (settingsModal) {
    settingsModal.addEventListener("click", (event) => {
      if (event.target === settingsModal) toggleSettings(false);
    });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      toggleSettings(false);
      closeMobileSidebar();
    }
  });

  window.HarvishUI = {
    refreshSidebar: refreshSidebar,
  };
})();
