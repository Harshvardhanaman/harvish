(function () {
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

  modeButtons.forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.modeSelect));
  });

  // Delegate clicks so starter chips still work right after "New Chat" resets the panel.
  document.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-starter-prompt]");
    if (!chip || !input || !form) return;
    if (chip.dataset.starterMode) {
      setMode(chip.dataset.starterMode);
    }
    input.value = chip.dataset.starterPrompt;
    form.requestSubmit();
  });

  if (input && form) {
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
    });

    form.addEventListener("htmx:afterRequest", () => {
      input.value = "";
      input.focus();
      if (messages) {
        messages.scrollTop = messages.scrollHeight;
      }
    });
  }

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
})();
