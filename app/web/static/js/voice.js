(function () {
  const overlay = document.getElementById("voice-overlay");
  const openVoiceBtn = document.getElementById("open-voice-mode");
  const composerVoiceBtn = document.getElementById("composer-voice-btn");
  const closeVoiceBtn = document.getElementById("close-voice-overlay");
  const orbTrigger = document.getElementById("voice-orb-trigger");
  const micBtn = document.getElementById("voice-mic-btn");
  const micLabel = document.getElementById("voice-mic-label");
  const stopSpeechBtn = document.getElementById("voice-stop-speech-btn");
  const handsfreeToggle = document.getElementById("voice-handsfree-toggle");
  const statusText = document.getElementById("voice-status-text");
  const transcriptEl = document.getElementById("voice-transcript");
  const replyBox = document.getElementById("voice-reply-box");
  const sourcesBar = document.getElementById("voice-sources-bar");
  const errorBanner = document.getElementById("voice-error-banner");

  if (!overlay) return;

  const SpeechRecognitionAPI =
    window.SpeechRecognition || window.webkitSpeechRecognition || null;

  let isOpen = false;
  let isListening = false;
  let isProcessing = false;
  let isSpeaking = false;
  let recognition = null;
  let mediaStream = null;
  let audioCtx = null;
  let analyser = null;
  let micMeterId = null;

  function setStatus(state, label) {
    if (statusText) statusText.textContent = label;
    if (window.Harvish3D) window.Harvish3D.setState(state);
    if (stopSpeechBtn) {
      stopSpeechBtn.classList.toggle("hidden", state !== "speaking");
    }
    if (micLabel) {
      micLabel.textContent =
        state === "listening"
          ? "Listening... (tap to stop)"
          : state === "thinking"
            ? "Thinking..."
            : state === "speaking"
              ? "Speaking... (tap to interrupt)"
              : "Start listening";
    }
  }

  function showError(msg) {
    if (!errorBanner) return;
    if (!msg) {
      errorBanner.textContent = "";
      errorBanner.classList.add("hidden");
      return;
    }
    errorBanner.textContent = msg;
    errorBanner.classList.remove("hidden");
  }

  function stripMarkdownForSpeech(text) {
    return String(text || "")
      .replace(/```[\s\S]*?```/g, " code block omitted ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\*([^*]+)\*/g, "$1")
      .replace(/^#+\s*/gm, "")
      .replace(/^[-*]\s+/gm, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function stopMicMeter() {
    if (micMeterId !== null) {
      cancelAnimationFrame(micMeterId);
      micMeterId = null;
    }
    if (window.Harvish3D) window.Harvish3D.setAudioLevel(0);
    if (mediaStream) {
      mediaStream.getTracks().forEach((track) => track.stop());
      mediaStream = null;
    }
    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
    }
    analyser = null;
  }

  async function startMicMeter() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioContextAPI = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextAPI) return;
      audioCtx = new AudioContextAPI();
      const source = audioCtx.createMediaStreamSource(mediaStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      const data = new Uint8Array(analyser.frequencyBinCount);
      function tick() {
        if (!analyser || !isListening) return;
        analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) {
          const centered = (data[i] - 128) / 128;
          sum += centered * centered;
        }
        const rms = Math.sqrt(sum / data.length);
        if (window.Harvish3D) {
          window.Harvish3D.setAudioLevel(Math.min(1, rms * 4.5));
        }
        micMeterId = requestAnimationFrame(tick);
      }
      tick();
    } catch (e) {
      // SpeechRecognition can still operate even if Web Audio meter isn't active.
    }
  }

  function stopSpeaking() {
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    isSpeaking = false;
  }

  function stopListening() {
    isListening = false;
    if (recognition) {
      try {
        recognition.onend = null;
        recognition.stop();
      } catch (e) {}
      recognition = null;
    }
    stopMicMeter();
  }

  function speakReply(rawText) {
    const clean = stripMarkdownForSpeech(rawText);
    if (!window.speechSynthesis || !clean) {
      setStatus("idle", "Ready · Tap orb or press Space to speak");
      return;
    }

    stopSpeaking();
    const utterance = new SpeechSynthesisUtterance(clean);
    const voices = window.speechSynthesis.getVoices();
    const preferred =
      voices.find((v) => /en/i.test(v.lang) && /natural|google|aria|guy/i.test(v.name)) ||
      voices.find((v) => /en/i.test(v.lang));
    if (preferred) utterance.voice = preferred;
    utterance.rate = 1.02;
    utterance.pitch = 0.98;

    isSpeaking = true;
    setStatus("speaking", "Harvish is speaking · Tap orb to interrupt");

    utterance.onend = () => {
      isSpeaking = false;
      if (isOpen && handsfreeToggle && handsfreeToggle.checked) {
        startListening();
      } else {
        setStatus("idle", "Ready · Tap orb or press Space to speak");
      }
    };

    utterance.onerror = () => {
      isSpeaking = false;
      setStatus("idle", "Ready · Tap orb or press Space to speak");
    };

    window.speechSynthesis.speak(utterance);
  }

  async function sendVoiceQuestion(spokenText) {
    const cleaned = spokenText.trim();
    if (!cleaned) {
      setStatus("idle", "Didn't catch that · Tap orb to speak again");
      return;
    }

    isProcessing = true;
    showError("");
    setStatus("thinking", "Retrieving verified knowledge...");
    if (transcriptEl) transcriptEl.textContent = cleaned;

    const convInput = document.getElementById("conversation-id-input");
    const modeInput = document.getElementById("chat-mode-input");
    const payload = {
      message: cleaned,
      mode: modeInput ? modeInput.value : "factual",
    };
    if (convInput && convInput.value) {
      payload.conversation_id = convInput.value;
    }

    try {
      const resp = await fetch("/api/v1/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = (data && data.error && data.error.message) || "Voice request failed.";
        showError(msg);
        setStatus("idle", "Ready · Tap orb to try again");
        return;
      }

      if (convInput && data.conversation_id) {
        convInput.value = data.conversation_id;
      }
      if (window.HarvishUI) {
        window.HarvishUI.refreshSidebar();
      }

      if (replyBox) {
        replyBox.textContent = data.reply || "";
        replyBox.classList.remove("hidden");
      }
      if (sourcesBar) {
        sourcesBar.innerHTML = "";
        (data.sources || []).forEach((src) => {
          const pill = document.createElement("span");
          pill.className = "prism-source-pill rounded-xl px-3 py-1 text-[12px] font-medium";
          pill.textContent = src.label;
          sourcesBar.appendChild(pill);
        });
      }

      speakReply(data.reply || "");
    } catch (err) {
      showError("Network error while reaching Harvish.");
      setStatus("idle", "Ready · Tap orb to try again");
    } finally {
      isProcessing = false;
    }
  }

  function startListening() {
    if (!SpeechRecognitionAPI) {
      showError(
        "Voice recognition requires Chrome or Edge on desktop/Android. You can still type in chat."
      );
      setStatus("idle", "Browser speech recognition unavailable");
      return;
    }

    stopSpeaking();
    stopListening();
    showError("");

    recognition = new SpeechRecognitionAPI();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = false;

    let finalTranscript = "";
    isListening = true;
    setStatus("listening", "Listening... speak clearly to Harvish");
    if (transcriptEl) transcriptEl.textContent = "Listening...";
    startMicMeter();

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const chunk = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalTranscript += chunk + " ";
        } else {
          interim += chunk;
        }
      }
      const preview = (finalTranscript + interim).trim();
      if (transcriptEl && preview) {
        transcriptEl.textContent = preview;
      }
    };

    recognition.onerror = (event) => {
      if (event.error === "not-allowed") {
        showError("Microphone permission was blocked. Allow mic access in browser settings.");
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        showError(`Voice error: ${event.error}`);
      }
      stopListening();
      setStatus("idle", "Standby · Tap orb or press Space to speak");
    };

    recognition.onend = () => {
      const captured = finalTranscript.trim();
      stopListening();
      if (!isOpen) return;
      if (captured) {
        sendVoiceQuestion(captured);
      } else {
        setStatus("idle", "Standby · Tap orb or press Space to speak");
      }
    };

    try {
      recognition.start();
    } catch (e) {
      stopListening();
      setStatus("idle", "Standby · Tap orb to retry");
    }
  }

  function openVoiceMode() {
    isOpen = true;
    showError("");
    overlay.classList.remove("hidden");
    overlay.classList.add("flex");
    overlay.setAttribute("aria-hidden", "false");
    if (window.Harvish3D) {
      window.Harvish3D.mount("jarvis-voice-core");
      window.Harvish3D.setState("idle");
    }
    startListening();
  }

  function closeVoiceMode() {
    isOpen = false;
    stopListening();
    stopSpeaking();
    overlay.classList.add("hidden");
    overlay.classList.remove("flex");
    overlay.setAttribute("aria-hidden", "true");
    if (window.Harvish3D) {
      window.Harvish3D.setState("idle");
      if (document.getElementById("jarvis-core")) {
        window.Harvish3D.mount("jarvis-core");
      }
    }
  }

  function handleOrbOrMicClick() {
    if (isProcessing) return;
    if (isSpeaking) {
      stopSpeaking();
      startListening();
      return;
    }
    if (isListening) {
      stopListening();
      setStatus("idle", "Paused · Tap orb or press Space to speak");
    } else {
      startListening();
    }
  }

  if (openVoiceBtn) openVoiceBtn.addEventListener("click", openVoiceMode);
  if (composerVoiceBtn) composerVoiceBtn.addEventListener("click", openVoiceMode);
  if (closeVoiceBtn) closeVoiceBtn.addEventListener("click", closeVoiceMode);
  if (orbTrigger) orbTrigger.addEventListener("click", handleOrbOrMicClick);
  if (micBtn) micBtn.addEventListener("click", handleOrbOrMicClick);
  if (stopSpeechBtn) {
    stopSpeechBtn.addEventListener("click", () => {
      stopSpeaking();
      setStatus("idle", "Stopped · Tap orb or press Space to speak");
    });
  }

  document.addEventListener("keydown", (event) => {
    if (!isOpen) return;
    if (event.key === "Escape") {
      closeVoiceMode();
    } else if (event.code === "Space" && event.target === document.body) {
      event.preventDefault();
      handleOrbOrMicClick();
    }
  });
})();
