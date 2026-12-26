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

  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const modeInput = document.getElementById("chat-mode-input");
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
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  }

  modeButtons.forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.modeSelect));
  });

  // Delegate starter clicks so they still work right after "New conversation" resets the feed.
  document.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-starter-prompt]");
    if (!chip || !input || !form) return;
    if (chip.dataset.starterMode) {
      setMode(chip.dataset.starterMode);
    }
    input.value = chip.dataset.starterPrompt;
    resizeInput();
    form.requestSubmit();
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

  // Re-mount the 3D holographic core whenever "New conversation" restores #welcome-state.
  document.body.addEventListener("htmx:afterSwap", () => {
    if (document.getElementById("jarvis-core") && window.Harvish3D) {
      window.Harvish3D.mount();
    }
  });

  // Friend Invite Code Modal controls.
  const modal = document.getElementById("friend-modal");
  const openModalBtn = document.getElementById("open-friend-modal");
  const closeModalBtn = document.getElementById("close-friend-modal");

  function toggleModal(open) {
    if (!modal) return;
    modal.classList.toggle("hidden", !open);
    modal.classList.toggle("flex", open);
    modal.setAttribute("aria-hidden", open ? "false" : "true");
  }

  if (openModalBtn) openModalBtn.addEventListener("click", () => toggleModal(true));
  if (closeModalBtn) closeModalBtn.addEventListener("click", () => toggleModal(false));
  if (modal) {
    modal.addEventListener("click", (event) => {
      if (event.target === modal) toggleModal(false);
    });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") toggleModal(false);
  });
})();
