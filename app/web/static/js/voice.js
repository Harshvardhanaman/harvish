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
  const voicePresetSelect = document.getElementById("voice-preset-select");
  const sttSelect = document.getElementById("voice-stt-select");
  const statusText = document.getElementById("voice-status-text");
  const transcriptEl = document.getElementById("voice-transcript");
  const replyBox = document.getElementById("voice-reply-box");
  const sourcesBar = document.getElementById("voice-sources-bar");
  const errorBanner = document.getElementById("voice-error-banner");

  if (!overlay) return;

  const SpeechRecognitionAPI =
    window.SpeechRecognition || window.webkitSpeechRecognition || null;

  // Restore preferred male voice & speech engine from localStorage.
  try {
    const savedVoice = localStorage.getItem("harvish-voice-preset");
    if (savedVoice && voicePresetSelect) voicePresetSelect.value = savedVoice;
    const savedStt = localStorage.getItem("harvish-voice-stt-v2");
    if (savedStt && sttSelect) sttSelect.value = savedStt;
  } catch (e) {}

  if (voicePresetSelect) {
    voicePresetSelect.addEventListener("change", () => {
      try {
        localStorage.setItem("harvish-voice-preset", voicePresetSelect.value);
      } catch (e) {}
    });
  }
  if (sttSelect) {
    sttSelect.addEventListener("change", () => {
      try {
        localStorage.setItem("harvish-voice-stt-v2", sttSelect.value);
      } catch (e) {}
    });
  }

  let isOpen = false;
  let isListening = false;
  let isProcessing = false;
  let isSpeaking = false;

  // Gemini Smart Listen recorder state
  let mediaRecorder = null;
  let recordedChunks = [];
  let discardNextRecording = false;
  let maxRecordTimer = null;

  // Browser en-IN recognition state
  let recognition = null;

  // Shared Web Audio mic analyser state
  let mediaStream = null;
  let micAudioCtx = null;
  let micMeterId = null;

  // Neural Male MP3 playback state
  let activeAudioEl = null;
  let activeAudioUrl = null;
  let playbackCtx = null;
  let playbackMeterId = null;

  function setStatus(state, label) {
    if (statusText) statusText.textContent = label;
    if (window.Harvish3D) window.Harvish3D.setState(state);
    if (stopSpeechBtn) {
      stopSpeechBtn.classList.toggle("hidden", state !== "speaking");
    }
    if (micLabel) {
      micLabel.textContent =
        state === "listening"
          ? "Listening... (tap orb to send)"
          : state === "thinking"
            ? "Processing..."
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

  function normalizeBrowserTranscript(raw) {
    return String(raw || "")
      .replace(/\b(harvis|harvest|harvey|harbish|harvesh|harish)\b/gi, "Harvish")
      .replace(/\bharsh\s+vardhan\b/gi, "Harshvardhan")
      .trim();
  }

  function stripMarkdownForSpeech(text) {
    return String(text || "")
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\*([^*]+)\*/g, "$1")
      .replace(/^#+\s*/gm, "")
      .replace(/^[-*]\s+/gm, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function cleanupMicStream() {
    if (maxRecordTimer) {
      clearTimeout(maxRecordTimer);
      maxRecordTimer = null;
    }
    if (micMeterId !== null) {
      cancelAnimationFrame(micMeterId);
      micMeterId = null;
    }
    if (window.Harvish3D && !isSpeaking) window.Harvish3D.setAudioLevel(0);
    if (mediaStream) {
      mediaStream.getTracks().forEach((track) => track.stop());
      mediaStream = null;
    }
    if (micAudioCtx) {
      micAudioCtx.close().catch(() => {});
      micAudioCtx = null;
    }
  }

  function stopSpeaking() {
    if (playbackMeterId !== null) {
      cancelAnimationFrame(playbackMeterId);
      playbackMeterId = null;
    }
    if (activeAudioEl) {
      try {
        activeAudioEl.pause();
        activeAudioEl.src = "";
      } catch (e) {}
      activeAudioEl = null;
    }
    if (activeAudioUrl) {
      URL.revokeObjectURL(activeAudioUrl);
      activeAudioUrl = null;
    }
    if (playbackCtx) {
      playbackCtx.close().catch(() => {});
      playbackCtx = null;
    }
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    if (window.Harvish3D) window.Harvish3D.setAudioLevel(0);
    isSpeaking = false;
  }

  function stopListening(discardAudio) {
    isListening = false;
    discardNextRecording = Boolean(discardAudio);

    if (mediaRecorder && mediaRecorder.state !== "inactive") {
      try {
        mediaRecorder.stop();
      } catch (e) {}
    }
    mediaRecorder = null;

    if (recognition) {
      try {
        if (discardAudio) recognition.onend = null;
        recognition.stop();
      } catch (e) {}
      recognition = null;
    }
    cleanupMicStream();
  }

  function finishSpeakingCycle() {
    isSpeaking = false;
    if (window.Harvish3D) window.Harvish3D.setAudioLevel(0);
    if (isOpen && handsfreeToggle && handsfreeToggle.checked) {
      startListening();
    } else {
      setStatus("idle", "Ready · Tap orb or press Space to speak");
    }
  }

  // Strict Male-only browser voice fallback (never picks robotic female Zira/Aria).
  function pickMaleBrowserVoice() {
    if (!window.speechSynthesis) return null;
    const voices = window.speechSynthesis.getVoices();
    const femalePattern = /zira|aria|jenny|hazel|neerja|heera|samantha|victoria|female|susan|eva/i;
    const malePattern = /ryan|prabhat|andrew|guy|christopher|brian|daniel|george|david|mark|male/i;
    const enVoices = voices.filter((v) => /en/i.test(v.lang) && !femalePattern.test(v.name));
    return (
      enVoices.find((v) => /natural|online/i.test(v.name) && malePattern.test(v.name)) ||
      enVoices.find((v) => malePattern.test(v.name)) ||
      enVoices[0] ||
      null
    );
  }

  function speakBrowserFallback(rawText) {
    const clean = stripMarkdownForSpeech(rawText);
    if (!window.speechSynthesis || !clean) {
      finishSpeakingCycle();
      return;
    }

    const utterance = new SpeechSynthesisUtterance(clean);
    const maleVoice = pickMaleBrowserVoice();
    if (maleVoice) utterance.voice = maleVoice;
    utterance.rate = 1.0;
    utterance.pitch = 0.88;

    isSpeaking = true;
    setStatus("speaking", "Harvish is speaking · Tap orb to interrupt");
    utterance.onend = finishSpeakingCycle;
    utterance.onerror = finishSpeakingCycle;
    window.speechSynthesis.speak(utterance);
  }

  async function speakReply(rawText) {
    const clean = stripMarkdownForSpeech(rawText);
    if (!clean) {
      finishSpeakingCycle();
      return;
    }

    stopSpeaking();
    const voiceKey = voicePresetSelect ? voicePresetSelect.value : "jarvis_uk";
    setStatus("thinking", "Generating natural male voice...");

    try {
      const resp = await fetch("/api/v1/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean, voice: voiceKey }),
      });
      if (!resp.ok) {
        throw new Error("Neural TTS unavailable");
      }

      const blob = await resp.blob();
      if (!isOpen) return;

      activeAudioUrl = URL.createObjectURL(blob);
      const audioEl = new Audio(activeAudioUrl);
      activeAudioEl = audioEl;

      // Feed real spoken MP3 audio into Web Audio AnalyserNode for live 3D orb sync.
      try {
        const AudioContextAPI = window.AudioContext || window.webkitAudioContext;
        if (AudioContextAPI) {
          playbackCtx = new AudioContextAPI();
          const source = playbackCtx.createMediaElementSource(audioEl);
          const analyserNode = playbackCtx.createAnalyser();
          analyserNode.fftSize = 256;
          source.connect(analyserNode);
          analyserNode.connect(playbackCtx.destination);

          const data = new Uint8Array(analyserNode.frequencyBinCount);
          function trackPlayback() {
            if (!isSpeaking || !playbackCtx) return;
            analyserNode.getByteTimeDomainData(data);
            let sum = 0;
            for (let i = 0; i < data.length; i++) {
              const centered = (data[i] - 128) / 128;
              sum += centered * centered;
            }
            const rms = Math.sqrt(sum / data.length);
            if (window.Harvish3D) {
              window.Harvish3D.setAudioLevel(Math.min(1, rms * 4.2));
            }
            playbackMeterId = requestAnimationFrame(trackPlayback);
          }
          audioEl.onplay = () => trackPlayback();
        }
      } catch (e) {}

      isSpeaking = true;
      setStatus("speaking", "Harvish is speaking · Tap orb to interrupt");

      audioEl.onended = () => {
        stopSpeaking();
        finishSpeakingCycle();
      };
      audioEl.onerror = () => {
        stopSpeaking();
        speakBrowserFallback(clean);
      };

      await audioEl.play();
    } catch (err) {
      if (isOpen) {
        speakBrowserFallback(clean);
      }
    }
  }

  async function postChatWithRecovery(cleaned, retryFresh) {
    const convInput = document.getElementById("conversation-id-input");
    const modeInput = document.getElementById("chat-mode-input");
    const payload = {
      message: cleaned,
      mode: modeInput ? modeInput.value : "factual",
    };
    if (!retryFresh && convInput && convInput.value) {
      payload.conversation_id = convInput.value;
    }

    const resp = await fetch("/api/v1/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();

    // Auto-recover if the active thread was deleted from the sidebar/bin.
    if (
      resp.status === 404 &&
      !retryFresh &&
      data &&
      data.error &&
      data.error.code === "CONVERSATION_NOT_FOUND"
    ) {
      if (convInput) convInput.value = "";
      return postChatWithRecovery(cleaned, true);
    }
    return { resp, data };
  }

  async function sendVoiceQuestion(spokenText) {
    const cleaned = spokenText.trim();
    if (!cleaned || isProcessing) {
      if (!cleaned) setStatus("idle", "Didn't catch speech · Tap orb to speak again");
      return;
    }

    isProcessing = true;
    showError("");
    setStatus("thinking", "Retrieving verified knowledge...");
    if (transcriptEl) transcriptEl.textContent = cleaned;

    try {
      const { resp, data } = await postChatWithRecovery(cleaned, false);
      if (!resp.ok) {
        const msg = (data && data.error && data.error.message) || "Voice request failed.";
        showError(msg);
        setStatus("idle", "Ready · Tap orb to try again");
        return;
      }

      const convInput = document.getElementById("conversation-id-input");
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

      await speakReply(data.reply || "");
    } catch (err) {
      showError("Network error while reaching Harvish.");
      setStatus("idle", "Ready · Tap orb to try again");
    } finally {
      isProcessing = false;
    }
  }

  async function transcribeRecordedBlob(blob, mimeType) {
    if (!blob || blob.size < 1200 || isProcessing) {
      if (!isProcessing) setStatus("idle", "No speech detected · Tap orb to speak");
      return;
    }

    isProcessing = true;
    setStatus("thinking", "Gemini is understanding your voice...");
    if (transcriptEl) transcriptEl.textContent = "Transcribing your voice...";

    try {
      const ext = mimeType.includes("mp4") ? "mp4" : mimeType.includes("ogg") ? "ogg" : "webm";
      const formData = new FormData();
      formData.append("audio", blob, `voice.${ext}`);

      const resp = await fetch("/api/v1/voice/transcribe", {
        method: "POST",
        body: formData,
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg =
          resp.status === 429
            ? "Gemini daily voice quota reached — switch to Browser Fast (en-IN) above."
            : (data && data.error && data.error.message) || "Could not transcribe audio.";
        showError(msg);
        isProcessing = false;
        setStatus("idle", "Quota limit · Switch to Browser Fast (en-IN)");
        return;
      }

      const text = (data.text || "").trim();
      isProcessing = false;
      if (!text) {
        if (transcriptEl) transcriptEl.textContent = "Didn't catch that — try speaking again.";
        setStatus("idle", "Standby · Tap orb or press Space to speak");
        return;
      }
      await sendVoiceQuestion(text);
    } catch (err) {
      isProcessing = false;
      showError("Network error while transcribing voice.");
      setStatus("idle", "Ready · Tap orb to try again");
    }
  }

  async function startGeminiSmartListen() {
    if (isProcessing) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      startBrowserFastListen();
      return;
    }

    stopSpeaking();
    stopListening(true);
    showError("");

    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      showError("Microphone permission was blocked. Allow mic access in browser settings.");
      setStatus("idle", "Microphone blocked");
      return;
    }

    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
    const mimeType = candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "audio/webm";

    recordedChunks = [];
    discardNextRecording = false;
    isListening = true;
    setStatus("listening", "Gemini Smart Listen · Speak naturally (pause or tap orb to send)");
    if (transcriptEl) transcriptEl.textContent = "Listening to your voice...";

    const recorder = new MediaRecorder(mediaStream, { mimeType });
    mediaRecorder = recorder;

    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) {
        recordedChunks.push(event.data);
      }
    };

    recorder.onstop = () => {
      const shouldDiscard = discardNextRecording || !isOpen;
      const blob = new Blob(recordedChunks, { type: mimeType });
      recordedChunks = [];
      cleanupMicStream();
      if (!shouldDiscard) {
        transcribeRecordedBlob(blob, mimeType);
      }
    };

    recorder.start(200);

    maxRecordTimer = setTimeout(() => {
      if (isListening && mediaRecorder && mediaRecorder.state === "recording") {
        isListening = false;
        mediaRecorder.stop();
      }
    }, 20000);

    try {
      const AudioContextAPI = window.AudioContext || window.webkitAudioContext;
      if (AudioContextAPI) {
        micAudioCtx = new AudioContextAPI();
        const source = micAudioCtx.createMediaStreamSource(mediaStream);
        const analyserNode = micAudioCtx.createAnalyser();
        analyserNode.fftSize = 256;
        source.connect(analyserNode);

        const data = new Uint8Array(analyserNode.frequencyBinCount);
        let heardSpeech = false;
        let silenceStart = 0;

        function monitorMic() {
          if (!isListening || !micAudioCtx) return;
          analyserNode.getByteTimeDomainData(data);
          let sum = 0;
          for (let i = 0; i < data.length; i++) {
            const centered = (data[i] - 128) / 128;
            sum += centered * centered;
          }
          const rms = Math.sqrt(sum / data.length);
          if (window.Harvish3D) {
            window.Harvish3D.setAudioLevel(Math.min(1, rms * 4.8));
          }

          const now = performance.now();
          if (rms > 0.024) {
            heardSpeech = true;
            silenceStart = 0;
          } else if (heardSpeech && rms < 0.015) {
            if (!silenceStart) silenceStart = now;
            if (now - silenceStart > 1400) {
              isListening = false;
              if (mediaRecorder && mediaRecorder.state === "recording") {
                mediaRecorder.stop();
              }
              return;
            }
          }
          micMeterId = requestAnimationFrame(monitorMic);
        }
        monitorMic();
      }
    } catch (e) {}
  }

  async function startBrowserMicMeter() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioContextAPI = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextAPI) return;
      micAudioCtx = new AudioContextAPI();
      const source = micAudioCtx.createMediaStreamSource(mediaStream);
      const analyserNode = micAudioCtx.createAnalyser();
      analyserNode.fftSize = 256;
      source.connect(analyserNode);
      const data = new Uint8Array(analyserNode.frequencyBinCount);
      function tick() {
        if (!isListening || !micAudioCtx) return;
        analyserNode.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) {
          const centered = (data[i] - 128) / 128;
          sum += centered * centered;
        }
        const rms = Math.sqrt(sum / data.length);
        if (window.Harvish3D) window.Harvish3D.setAudioLevel(Math.min(1, rms * 4.5));
        micMeterId = requestAnimationFrame(tick);
      }
      tick();
    } catch (e) {}
  }

  function startBrowserFastListen() {
    if (isProcessing) return;
    if (!SpeechRecognitionAPI) {
      showError("Browser speech recognition requires Chrome or Edge. Switch to Gemini Smart Listen.");
      setStatus("idle", "Browser speech unavailable");
      return;
    }

    stopSpeaking();
    stopListening(true);
    showError("");

    recognition = new SpeechRecognitionAPI();
    recognition.lang = "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;

    let finalTranscript = "";
    isListening = true;
    setStatus("listening", "Browser Fast (en-IN) · Speak naturally to Harvish");
    if (transcriptEl) transcriptEl.textContent = "Listening...";
    startBrowserMicMeter();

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
      const preview = normalizeBrowserTranscript(finalTranscript + interim);
      if (transcriptEl && preview) transcriptEl.textContent = preview;
    };

    recognition.onerror = (event) => {
      if (event.error === "not-allowed") {
        showError("Microphone permission was blocked.");
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        showError(`Voice error: ${event.error}`);
      }
      stopListening(true);
      setStatus("idle", "Standby · Tap orb or press Space to speak");
    };

    recognition.onend = () => {
      const captured = normalizeBrowserTranscript(finalTranscript);
      stopListening(true);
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
      stopListening(true);
      setStatus("idle", "Standby · Tap orb to retry");
    }
  }

  function startListening() {
    if (isProcessing) return;
    const mode = sttSelect ? sttSelect.value : "browser";
    if (mode === "gemini") {
      startGeminiSmartListen();
    } else {
      startBrowserFastListen();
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
    stopListening(true);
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
      isListening = false;
      discardNextRecording = false;
      if (mediaRecorder && mediaRecorder.state === "recording") {
        mediaRecorder.stop();
      } else if (recognition) {
        try {
          recognition.stop();
        } catch (e) {}
      }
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
