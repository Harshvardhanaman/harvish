(function () {
  let state = "idle"; // "idle" | "listening" | "thinking" | "speaking"
  let audioLevel = 0;
  let smoothAudio = 0;
  let pointerX = 0;
  let pointerY = 0;
  let smoothX = 0;
  let smoothY = 0;
  let animFrameId = null;
  let activeCanvasId = "jarvis-core";

  // 108 evenly distributed 3D nodes on a Fibonacci neural sphere.
  const NODE_COUNT = 108;
  const sphereNodes = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < NODE_COUNT; i++) {
    const y = 1 - (i / (NODE_COUNT - 1)) * 2;
    const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    sphereNodes.push({
      x: Math.cos(theta) * radiusAtY,
      y: y,
      z: Math.sin(theta) * radiusAtY,
      phase: i * 0.27,
    });
  }

  function rotate3D(x, y, z, rx, ry, rz) {
    const cosY = Math.cos(ry);
    const sinY = Math.sin(ry);
    const x1 = x * cosY - z * sinY;
    const z1 = x * sinY + z * cosY;

    const cosX = Math.cos(rx);
    const sinX = Math.sin(rx);
    const y2 = y * cosX - z1 * sinX;
    const z2 = y * sinX + z1 * cosX;

    const cosZ = Math.cos(rz);
    const sinZ = Math.sin(rz);
    return {
      x: x1 * cosZ - y2 * sinZ,
      y: x1 * sinZ + y2 * cosZ,
      z: z2,
    };
  }

  function project(p, cx, cy, scale, fov) {
    const depth = fov / (fov + p.z);
    return {
      x: cx + p.x * scale * depth,
      y: cy + p.y * scale * depth,
      depth: depth,
      z: p.z,
    };
  }

  function getPalette() {
    const isDark = document.documentElement.classList.contains("dark");
    if (state === "speaking") {
      return {
        primary: "16, 185, 129",   // Resonant emerald
        secondary: "34, 211, 238", // Arctic cyan
        tertiary: "59, 130, 246",
        coreGlow: "rgba(16, 185, 129, 0.34)",
      };
    }
    if (state === "listening") {
      return {
        primary: "56, 189, 248",   // Bright sky cyan
        secondary: "34, 211, 238",
        tertiary: "16, 185, 129",
        coreGlow: "rgba(56, 189, 248, 0.38)",
      };
    }
    if (state === "thinking") {
      return {
        primary: "59, 130, 246",   // Accelerated cobalt
        secondary: "34, 211, 238",
        tertiary: "245, 158, 11",  // Telemetry amber spark
        coreGlow: "rgba(59, 130, 246, 0.34)",
      };
    }
    if (isDark) {
      return {
        primary: "34, 211, 238",
        secondary: "59, 130, 246",
        tertiary: "16, 185, 129",
        coreGlow: "rgba(34, 211, 238, 0.28)",
      };
    }
    return {
      primary: "2, 132, 199",
      secondary: "37, 99, 235",
      tertiary: "5, 150, 105",
      coreGlow: "rgba(14, 165, 233, 0.22)",
    };
  }

  function drawRing(ctx, cx, cy, radius, fov, rx, ry, rz, color, lineWidth, dashed) {
    const segments = 76;
    ctx.beginPath();
    for (let i = 0; i <= segments; i++) {
      const a = (i / segments) * Math.PI * 2;
      const p = rotate3D(Math.cos(a), Math.sin(a), 0, rx, ry, rz);
      const proj = project(p, cx, cy, radius, fov);
      if (i === 0) ctx.moveTo(proj.x, proj.y);
      else ctx.lineTo(proj.x, proj.y);
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.setLineDash(dashed ? [4, 6] : []);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function startCoreLoop(targetId) {
    if (targetId) activeCanvasId = targetId;

    if (animFrameId !== null) {
      cancelAnimationFrame(animFrameId);
      animFrameId = null;
    }

    const canvas = document.getElementById(activeCanvasId);
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let t = 0;

    function render() {
      if (!document.body.contains(canvas)) {
        animFrameId = null;
        return;
      }

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      const width = Math.max(220, rect.width || 260);
      const height = Math.max(220, rect.height || 260);
      if (
        canvas.width !== Math.round(width * dpr) ||
        canvas.height !== Math.round(height * dpr)
      ) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const speed =
        state === "thinking"
          ? 0.032
          : state === "speaking"
            ? 0.022
            : state === "listening"
              ? 0.017
              : 0.009;
      t += speed;
      smoothX += (pointerX - smoothX) * 0.06;
      smoothY += (pointerY - smoothY) * 0.06;

      // Synthetic harmonic wave when speaking so the 3D core visibly talks aloud.
      const targetAudio =
        state === "speaking"
          ? 0.35 + Math.abs(Math.sin(t * 7.5)) * 0.45 + Math.abs(Math.cos(t * 3.8)) * 0.2
          : audioLevel;
      smoothAudio += (targetAudio - smoothAudio) * 0.18;

      const cx = width / 2;
      const cy = height / 2;
      const baseRadius = Math.min(width, height) * 0.29;
      const pulse = 1 + Math.sin(t * 2.4) * 0.03 + smoothAudio * 0.2;
      const radius = baseRadius * pulse;
      const fov = 3.2;
      const pal = getPalette();

      // Volumetric core ambient aura
      const aura = ctx.createRadialGradient(cx, cy, radius * 0.1, cx, cy, radius * 1.65);
      aura.addColorStop(0, pal.coreGlow);
      aura.addColorStop(0.55, `rgba(${pal.secondary}, 0.12)`);
      aura.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = aura;
      ctx.beginPath();
      ctx.arc(cx, cy, radius * 1.65, 0, Math.PI * 2);
      ctx.fill();

      // Three counter-rotating 3D gyroscopic rings
      drawRing(
        ctx,
        cx,
        cy,
        radius * (1.36 + smoothAudio * 0.08),
        fov,
        1.12 + smoothY * 0.45,
        t * 0.8 + smoothX * 0.55,
        t * 0.35,
        `rgba(${pal.primary}, 0.58)`,
        1.5,
        false
      );
      drawRing(
        ctx,
        cx,
        cy,
        radius * 1.22,
        fov,
        -0.85 + smoothY * 0.35,
        -t * 1.08 + smoothX * 0.45,
        0.5,
        `rgba(${pal.secondary}, 0.48)`,
        1.15,
        true
      );
      drawRing(
        ctx,
        cx,
        cy,
        radius * (1.5 + smoothAudio * 0.12),
        fov,
        0.55 - smoothY * 0.3,
        t * 0.45 - smoothX * 0.4,
        -t * 0.25,
        `rgba(${pal.tertiary}, 0.36)`,
        1.05,
        false
      );

      // Project 3D neural sphere nodes with live audio displacement
      const rx = 0.35 + smoothY * 0.55 + Math.sin(t * 0.6) * 0.12;
      const ry = t + smoothX * 0.75;
      const projected = [];

      for (let i = 0; i < sphereNodes.length; i++) {
        const n = sphereNodes[i];
        const amp = state === "thinking" ? 0.09 : 0.04 + smoothAudio * 0.16;
        const wave = 1 + Math.sin(t * 3.1 + n.phase) * amp;
        const p = rotate3D(n.x * wave, n.y * wave, n.z * wave, rx, ry, 0);
        projected.push(project(p, cx, cy, radius * 0.92, fov));
      }

      // Synaptic lattice connections
      ctx.lineWidth = 0.85;
      const maxDistSq = Math.pow(radius * 0.3, 2);
      for (let i = 0; i < projected.length; i++) {
        const a = projected[i];
        if (a.z > 0.35) continue;
        for (let j = i + 1; j < projected.length; j++) {
          const b = projected[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const distSq = dx * dx + dy * dy;
          if (distSq < maxDistSq) {
            const alpha = (1 - distSq / maxDistSq) * (0.24 + smoothAudio * 0.18) * a.depth;
            ctx.strokeStyle = `rgba(${pal.primary}, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
      }

      // Depth-sorted 3D nodes
      projected.sort((a, b) => b.z - a.z);
      for (let i = 0; i < projected.length; i++) {
        const pr = projected[i];
        const frontness = Math.max(0.18, Math.min(1, (1.2 - pr.z) * 0.55));
        const dotRadius = 1.2 + frontness * (2.1 + smoothAudio * 1.1);
        const colorRGB = i % 5 === 0 ? pal.tertiary : i % 3 === 0 ? pal.secondary : pal.primary;
        ctx.fillStyle = `rgba(${colorRGB}, ${(0.25 + frontness * 0.75).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(pr.x, pr.y, dotRadius, 0, Math.PI * 2);
        ctx.fill();
      }

      // Inner luminous core lens
      const core = ctx.createRadialGradient(cx, cy, 1, cx, cy, radius * 0.42);
      core.addColorStop(0, `rgba(${pal.primary}, 0.9)`);
      core.addColorStop(0.5, `rgba(${pal.secondary}, 0.28)`);
      core.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = core;
      ctx.beginPath();
      ctx.arc(cx, cy, radius * 0.42, 0, Math.PI * 2);
      ctx.fill();

      animFrameId = requestAnimationFrame(render);
    }

    render();
  }

  window.addEventListener(
    "mousemove",
    (event) => {
      pointerX = (event.clientX / window.innerWidth - 0.5) * 1.4;
      pointerY = (event.clientY / window.innerHeight - 0.5) * 1.4;
    },
    { passive: true }
  );

  document.addEventListener("mousemove", (event) => {
    const card = event.target.closest("[data-tilt-card]");
    if (!card) return;
    const rect = card.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width;
    const y = (event.clientY - rect.top) / rect.height;
    const tiltY = (x - 0.5) * 8;
    const tiltX = (0.5 - y) * 8;
    card.style.setProperty("--mx", `${(x * 100).toFixed(1)}%`);
    card.style.setProperty("--my", `${(y * 100).toFixed(1)}%`);
    card.style.transform = `perspective(900px) rotateX(${tiltX.toFixed(2)}deg) rotateY(${tiltY.toFixed(2)}deg) translateY(-2px)`;
  });

  document.addEventListener(
    "mouseleave",
    (event) => {
      if (event.target && event.target.matches && event.target.matches("[data-tilt-card]")) {
        event.target.style.transform = "";
      }
    },
    true
  );

  window.Harvish3D = {
    mount: startCoreLoop,
    setState: function (nextState) {
      state = nextState || "idle";
    },
    setAudioLevel: function (level) {
      audioLevel = Math.max(0, Math.min(1, Number(level) || 0));
    },
  };

  document.addEventListener("DOMContentLoaded", () => startCoreLoop("jarvis-core"));
})();
