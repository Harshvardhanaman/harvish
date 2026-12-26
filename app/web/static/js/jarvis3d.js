(function () {
  let state = "idle"; // "idle" | "thinking" | "speaking"
  let audioLevel = 0; // Hook reserved for Phase 17 real-time voice reactivity
  let pointerX = 0;
  let pointerY = 0;
  let smoothX = 0;
  let smoothY = 0;
  let animFrameId = null;

  // Generate 96 evenly distributed 3D points on a Fibonacci sphere.
  const NODE_COUNT = 96;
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
    // Rotate around Y
    const cosY = Math.cos(ry);
    const sinY = Math.sin(ry);
    const x1 = x * cosY - z * sinY;
    const z1 = x * sinY + z * cosY;
    // Rotate around X
    const cosX = Math.cos(rx);
    const sinX = Math.sin(rx);
    const y2 = y * cosX - z1 * sinX;
    const z2 = y * sinX + z1 * cosX;
    // Rotate around Z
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
    if (isDark) {
      return {
        primary: "34, 211, 238",   // Arctic cyan
        secondary: "59, 130, 246", // Prism cobalt
        tertiary: "16, 185, 129",  // Neural emerald
        coreGlow: "rgba(34, 211, 238, 0.28)",
        ringGlow: "rgba(56, 189, 248, 0.45)",
      };
    }
    return {
      primary: "2, 132, 199",      // Deep sapphire cyan
      secondary: "37, 99, 235",    // Cobalt
      tertiary: "5, 150, 105",     // Emerald
      coreGlow: "rgba(14, 165, 233, 0.22)",
      ringGlow: "rgba(2, 132, 199, 0.4)",
    };
  }

  function drawRing(ctx, cx, cy, radius, fov, rx, ry, rz, color, lineWidth, dashed) {
    const segments = 72;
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

  function startCoreLoop() {
    if (animFrameId !== null) {
      cancelAnimationFrame(animFrameId);
      animFrameId = null;
    }

    const canvas = document.getElementById("jarvis-core");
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
      const width = Math.max(220, rect.width || 240);
      const height = Math.max(220, rect.height || 240);
      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const speed = state === "thinking" ? 0.028 : state === "speaking" ? 0.022 : 0.009;
      t += speed;
      smoothX += (pointerX - smoothX) * 0.06;
      smoothY += (pointerY - smoothY) * 0.06;

      const cx = width / 2;
      const cy = height / 2;
      const baseRadius = Math.min(width, height) * 0.3;
      const pulse = 1 + Math.sin(t * 2.4) * 0.035 + audioLevel * 0.12;
      const radius = baseRadius * pulse;
      const fov = 3.2;
      const pal = getPalette();

      // Volumetric core ambient aura
      const aura = ctx.createRadialGradient(cx, cy, radius * 0.1, cx, cy, radius * 1.55);
      aura.addColorStop(0, pal.coreGlow);
      aura.addColorStop(0.55, `rgba(${pal.secondary}, 0.12)`);
      aura.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = aura;
      ctx.beginPath();
      ctx.arc(cx, cy, radius * 1.55, 0, Math.PI * 2);
      ctx.fill();

      // Three angled 3D gyroscopic orbital rings
      drawRing(
        ctx,
        cx,
        cy,
        radius * 1.38,
        fov,
        1.12 + smoothY * 0.45,
        t * 0.8 + smoothX * 0.55,
        t * 0.35,
        `rgba(${pal.primary}, 0.52)`,
        1.4,
        false
      );
      drawRing(
        ctx,
        cx,
        cy,
        radius * 1.22,
        fov,
        -0.85 + smoothY * 0.35,
        -t * 1.05 + smoothX * 0.45,
        0.5,
        `rgba(${pal.secondary}, 0.45)`,
        1.1,
        true
      );
      drawRing(
        ctx,
        cx,
        cy,
        radius * 1.5,
        fov,
        0.55 - smoothY * 0.3,
        t * 0.45 - smoothX * 0.4,
        -t * 0.25,
        `rgba(${pal.tertiary}, 0.32)`,
        1.0,
        false
      );

      // Project and depth-sort the 3D neural sphere nodes
      const rx = 0.35 + smoothY * 0.55 + Math.sin(t * 0.6) * 0.12;
      const ry = t + smoothX * 0.75;
      const projected = [];

      for (let i = 0; i < sphereNodes.length; i++) {
        const n = sphereNodes[i];
        const wave = 1 + Math.sin(t * 2.5 + n.phase) * (state === "thinking" ? 0.09 : 0.04);
        const p = rotate3D(n.x * wave, n.y * wave, n.z * wave, rx, ry, 0);
        const pr = project(p, cx, cy, radius * 0.92, fov);
        projected.push(pr);
      }

      // Draw subtle synaptic lattice connections between nearby front-facing nodes
      ctx.lineWidth = 0.8;
      for (let i = 0; i < projected.length; i++) {
        const a = projected[i];
        if (a.z > 0.35) continue;
        for (let j = i + 1; j < projected.length; j++) {
          const b = projected[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const distSq = dx * dx + dy * dy;
          if (distSq < 540) {
            const alpha = (1 - distSq / 540) * 0.22 * a.depth;
            ctx.strokeStyle = `rgba(${pal.primary}, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
      }

      // Sort back-to-front so nearer nodes render brighter and larger
      projected.sort((a, b) => b.z - a.z);
      for (let i = 0; i < projected.length; i++) {
        const pr = projected[i];
        const frontness = Math.max(0.18, Math.min(1, (1.2 - pr.z) * 0.55));
        const dotRadius = 1.1 + frontness * 2.1;
        const colorRGB = i % 5 === 0 ? pal.tertiary : i % 3 === 0 ? pal.secondary : pal.primary;
        ctx.fillStyle = `rgba(${colorRGB}, ${(0.25 + frontness * 0.75).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(pr.x, pr.y, dotRadius, 0, Math.PI * 2);
        ctx.fill();
      }

      // Inner luminous core lens
      const core = ctx.createRadialGradient(cx, cy, 1, cx, cy, radius * 0.38);
      core.addColorStop(0, `rgba(${pal.primary}, 0.85)`);
      core.addColorStop(0.5, `rgba(${pal.secondary}, 0.25)`);
      core.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = core;
      ctx.beginPath();
      ctx.arc(cx, cy, radius * 0.38, 0, Math.PI * 2);
      ctx.fill();

      animFrameId = requestAnimationFrame(render);
    }

    render();
  }

  // Track mouse globally for subtle 3D camera parallax across the holographic core.
  window.addEventListener(
    "mousemove",
    (event) => {
      pointerX = (event.clientX / window.innerWidth - 0.5) * 1.4;
      pointerY = (event.clientY / window.innerHeight - 0.5) * 1.4;
    },
    { passive: true }
  );

  // Subtle 3D perspective tilt + specular highlight tracking on interactive cards.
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

  document.addEventListener("DOMContentLoaded", startCoreLoop);
})();
