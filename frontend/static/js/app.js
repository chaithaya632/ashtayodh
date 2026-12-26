document.addEventListener("DOMContentLoaded", () => {
  const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  const scrollBehavior = prefersReducedMotion ? "auto" : "smooth";

  const cssEscape = (val) => {
    if (window.CSS && typeof window.CSS.escape === "function") return window.CSS.escape(val);
    return String(val).replace(/["\\]/g, "\\$&");
  };

  const renderInlineError = (container, message) => {
    container.innerHTML = "";
    const p = document.createElement("p");
    p.className = "inline-error-alert";
    p.setAttribute("role", "alert");
    p.textContent = message;
    container.appendChild(p);
  };

  // 0. Load silent looping background video only on capable desktop viewports
  const bgVideo = document.getElementById("epicBgVideo");
  if (bgVideo instanceof HTMLVideoElement) {
    bgVideo.muted = true;
    bgVideo.defaultMuted = true;
    const saveData = Boolean(navigator.connection && navigator.connection.saveData);
    const shouldLoadVideo = !prefersReducedMotion && !saveData && window.innerWidth >= 768;
    const bgSource = bgVideo.querySelector("source[data-src]");
    if (shouldLoadVideo && bgSource instanceof HTMLSourceElement && bgSource.dataset.src) {
      bgSource.src = bgSource.dataset.src;
      bgSource.removeAttribute("data-src");
      bgVideo.load();
      bgVideo.play().catch(() => {});
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) bgVideo.pause();
        else bgVideo.play().catch(() => {});
      });
    } else {
      bgVideo.pause();
    }
  }

  // 1. Ambient Cultural War-Epic Gold Ember Particle Atmosphere
  const canvas = document.getElementById("epicEmberCanvas");
  if (canvas instanceof HTMLCanvasElement && !prefersReducedMotion) {
    const ctx = canvas.getContext("2d");
    if (ctx) {
      let width = 0;
      let height = 0;
      const resize = () => {
        width = canvas.width = window.innerWidth;
        height = canvas.height = window.innerHeight;
      };
      resize();
      window.addEventListener("resize", resize, { passive: true });

      const count = width < 768 ? 22 : 46;
      const particles = Array.from({ length: count }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        r: 0.9 + Math.random() * 2.1,
        vy: -(0.18 + Math.random() * 0.45),
        vx: (Math.random() - 0.5) * 0.24,
        alpha: 0.22 + Math.random() * 0.48,
        gold: Math.random() > 0.28,
      }));

      let rafId = 0;
      const tick = () => {
        rafId = 0;
        if (document.hidden) return;
        ctx.clearRect(0, 0, width, height);
        for (const p of particles) {
          p.x += p.vx + Math.sin(p.y * 0.01) * 0.14;
          p.y += p.vy;
          if (p.y < -12) {
            p.y = height + 12;
            p.x = Math.random() * width;
          }
          if (p.x < -12) p.x = width + 12;
          if (p.x > width + 12) p.x = -12;

          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
          ctx.fillStyle = p.gold
            ? `rgba(254, 187, 96, ${p.alpha})`
            : `rgba(222, 73, 51, ${p.alpha})`;
          ctx.fill();
        }
        rafId = window.requestAnimationFrame(tick);
      };
      const startEmbers = () => {
        if (!rafId && !document.hidden) rafId = window.requestAnimationFrame(tick);
      };
      const stopEmbers = () => {
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
      };
      startEmbers();
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) stopEmbers();
        else startEmbers();
      });
      window.addEventListener("beforeunload", stopEmbers);
    }
  }

  // 2. Museum Vitrine Pointer Light Refraction + Ember Trail & Click Burst FX (Fine Pointer Only)
  if (!prefersReducedMotion && finePointer) {
    const fxCanvas = document.createElement("canvas");
    fxCanvas.id = "cursorFxCanvas";
    fxCanvas.setAttribute("aria-hidden", "true");
    document.body.appendChild(fxCanvas);

    const fxCtx = fxCanvas.getContext("2d");
    let fxWidth = 0;
    let fxHeight = 0;
    let dpr = 1;
    const resizeFx = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      fxWidth = window.innerWidth;
      fxHeight = window.innerHeight;
      fxCanvas.width = Math.floor(fxWidth * dpr);
      fxCanvas.height = Math.floor(fxHeight * dpr);
      if (fxCtx) fxCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resizeFx();
    window.addEventListener("resize", resizeFx, { passive: true });

    const fxSparks = [];
    const fxRipples = [];
    let fxRaf = 0;
    let lastTrailX = -100;
    let lastTrailY = -100;

    const sparkPalette = [
      [254, 187, 96],  // Antique Champagne Gold
      [255, 251, 239], // Warm Ivory
      [222, 73, 51],   // Terracotta
      [144, 39, 36],   // Deep Maroon
    ];

    const spawnSpark = (x, y, vx, vy, radius, life, colorIdx) => {
      if (fxSparks.length > 140) fxSparks.shift();
      fxSparks.push({ x, y, vx, vy, r: radius, age: 0, life, color: sparkPalette[colorIdx] });
    };

    const clearFxCanvas = () => {
      fxSparks.length = 0;
      fxRipples.length = 0;
      if (fxRaf) {
        window.cancelAnimationFrame(fxRaf);
        fxRaf = 0;
      }
      if (fxCtx) fxCtx.clearRect(0, 0, fxWidth, fxHeight);
    };

    const isNavigationTrigger = (target) => {
      if (!(target instanceof Element)) return false;
      const anchor = target.closest("a[href]");
      if (anchor) {
        const href = anchor.getAttribute("href") || "";
        const isInPage =
          href.startsWith("#") ||
          anchor.hasAttribute("data-load-event") ||
          anchor.hasAttribute("data-select-tab") ||
          anchor.hasAttribute("data-scroll-finance") ||
          anchor.hasAttribute("data-flyout-team-url") ||
          anchor.hasAttribute("data-team-stats-url");
        if (!isInPage) return true;
      }
      return Boolean(target.closest('button[type="submit"], input[type="submit"]'));
    };

    const ensureFxLoop = () => {
      if (!fxRaf && fxCtx) {
        fxRaf = window.requestAnimationFrame(renderFx);
      }
    };

    const renderFx = () => {
      fxRaf = 0;
      if (!fxCtx || document.hidden) return;
      fxCtx.clearRect(0, 0, fxWidth, fxHeight);

      let keepRunning = false;

      for (let i = fxRipples.length - 1; i >= 0; i--) {
        const rp = fxRipples[i];
        rp.age += 1;
        const t = rp.age / rp.life;
        if (t >= 1) {
          fxRipples.splice(i, 1);
          continue;
        }
        keepRunning = true;
        const ease = 1 - Math.pow(1 - t, 3);
        const radius = rp.startR + (rp.endR - rp.startR) * ease;
        const alpha = (1 - t) * rp.alpha;
        fxCtx.beginPath();
        fxCtx.arc(rp.x, rp.y, radius, 0, Math.PI * 2);
        fxCtx.lineWidth = rp.lineWidth * (1 - t * 0.5);
        fxCtx.strokeStyle = `rgba(${rp.rgb[0]}, ${rp.rgb[1]}, ${rp.rgb[2]}, ${alpha.toFixed(3)})`;
        fxCtx.stroke();
      }

      for (let i = fxSparks.length - 1; i >= 0; i--) {
        const sp = fxSparks[i];
        sp.age += 1;
        const t = sp.age / sp.life;
        if (t >= 1) {
          fxSparks.splice(i, 1);
          continue;
        }
        keepRunning = true;
        sp.vx *= 0.94;
        sp.vy = sp.vy * 0.94 + 0.04;
        sp.x += sp.vx;
        sp.y += sp.vy;
        const alpha = (1 - t) * 0.92;
        const curR = Math.max(0.4, sp.r * (1 - t * 0.65));
        fxCtx.beginPath();
        fxCtx.arc(sp.x, sp.y, curR, 0, Math.PI * 2);
        fxCtx.fillStyle = `rgba(${sp.color[0]}, ${sp.color[1]}, ${sp.color[2]}, ${alpha.toFixed(3)})`;
        fxCtx.fill();
      }

      if (keepRunning) {
        fxRaf = window.requestAnimationFrame(renderFx);
      }
    };

    let spotlightRaf = 0;
    let pendingSpotlight = null;

    document.addEventListener(
      "pointermove",
      (e) => {
        const panel = e.target instanceof Element ? e.target.closest(".glass-panel") : null;
        if (panel instanceof HTMLElement) {
          pendingSpotlight = { panel, x: e.clientX, y: e.clientY };
          if (!spotlightRaf) {
            spotlightRaf = window.requestAnimationFrame(() => {
              spotlightRaf = 0;
              if (pendingSpotlight) {
                const { panel: p, x, y } = pendingSpotlight;
                const rect = p.getBoundingClientRect();
                p.style.setProperty("--mx", `${x - rect.left}px`);
                p.style.setProperty("--my", `${y - rect.top}px`);
                pendingSpotlight = null;
              }
            });
          }
        }

        if (e.pointerType !== "mouse") return;

        const moveDist = Math.hypot(e.clientX - lastTrailX, e.clientY - lastTrailY);
        if (moveDist >= 10) {
          lastTrailX = e.clientX;
          lastTrailY = e.clientY;
          spawnSpark(
            e.clientX + (Math.random() - 0.5) * 6,
            e.clientY + (Math.random() - 0.5) * 6,
            (Math.random() - 0.5) * 0.9,
            -0.3 - Math.random() * 0.7,
            1.4 + Math.random() * 1.6,
            24,
            Math.random() > 0.28 ? 0 : 2
          );
          ensureFxLoop();
        }
      },
      { passive: true }
    );

    document.addEventListener(
      "pointerdown",
      (e) => {
        if (isNavigationTrigger(e.target)) {
          clearFxCanvas();
          return;
        }
        const x = e.clientX;
        const y = e.clientY;

        // Expanding royal crest double-ring shockwave on click/tap
        fxRipples.push({
          x,
          y,
          startR: 4,
          endR: 42,
          lineWidth: 2.2,
          alpha: 0.9,
          age: 0,
          life: 28,
          rgb: [254, 187, 96],
        });
        fxRipples.push({
          x,
          y,
          startR: 2,
          endR: 28,
          lineWidth: 1.6,
          alpha: 0.75,
          age: 0,
          life: 22,
          rgb: [222, 73, 51],
        });

        // Radial gold & terracotta ember spark burst
        const burstCount = 12;
        for (let i = 0; i < burstCount; i++) {
          const angle = (Math.PI * 2 * i) / burstCount + (Math.random() - 0.5) * 0.3;
          const speed = 1.6 + Math.random() * 2.6;
          spawnSpark(
            x,
            y,
            Math.cos(angle) * speed,
            Math.sin(angle) * speed - 0.4,
            1.6 + Math.random() * 2.0,
            26 + Math.floor(Math.random() * 10),
            i % 3 === 0 ? 1 : i % 2 === 0 ? 0 : 2
          );
        }
        ensureFxLoop();
      },
      { passive: true }
    );

    window.addEventListener("beforeunload", clearFxCanvas);
    window.addEventListener("pagehide", clearFxCanvas);
    window.addEventListener("pageshow", clearFxCanvas);
    document.addEventListener("submit", clearFxCanvas, true);
    document.addEventListener("click", (e) => {
      if (isNavigationTrigger(e.target)) clearFxCanvas();
    }, true);
  }

  // 2b. Fallback Same-Origin Prefetch (when Speculation Rules are unsupported) + Player Photo Preview
  const supportsSpeculationRules =
    typeof HTMLScriptElement !== "undefined" &&
    typeof HTMLScriptElement.supports === "function" &&
    HTMLScriptElement.supports("speculationrules");
  if (!supportsSpeculationRules) {
    const prefetchedUrls = new Set();
    const prefetchLink = (anchor) => {
      if (!(anchor instanceof HTMLAnchorElement)) return;
      const href = anchor.getAttribute("href") || "";
      if (!href.startsWith("/") || href.startsWith("//") || href.startsWith("/#")) return;
      if (
        href === "/admin" ||
        href.startsWith("/admin/") ||
        href.startsWith("/player/") ||
        href.startsWith("/partials/") ||
        href.startsWith("/api/") ||
        href.includes("/logout") ||
        href.endsWith(".pdf") ||
        anchor.hasAttribute("data-load-event") ||
        anchor.hasAttribute("data-select-tab")
      ) {
        return;
      }
      const cleanHref = href.split("#")[0];
      if (!cleanHref || cleanHref === window.location.pathname || prefetchedUrls.has(cleanHref)) return;
      prefetchedUrls.add(cleanHref);
      const link = document.createElement("link");
      link.rel = "prefetch";
      link.as = "document";
      link.href = cleanHref;
      document.head.appendChild(link);
    };

    document.addEventListener("pointerenter", (e) => {
      if (e.target instanceof Element) prefetchLink(e.target.closest("a[href]"));
    }, { capture: true, passive: true });
    document.addEventListener("touchstart", (e) => {
      if (e.target instanceof Element) prefetchLink(e.target.closest("a[href]"));
    }, { capture: true, passive: true });
  }

  const playerPhotoInput = document.getElementById("photo");
  const playerPhotoPreview = document.getElementById("playerPhotoPreview");
  const playerPhotoPreviewImg = document.getElementById("playerPhotoPreviewImg");
  // 2c. Global 7 MB Image Validator & Client-Side Auto-Compression (prevents Vercel 413 screens)
  const MAX_USER_IMAGE_BYTES = 7 * 1024 * 1024;
  const MAX_SERVER_SAFE_BYTES = 3_300_000;
  const MAX_COMBINED_UPLOAD_BYTES = 3_400_000;
  const COMPRESS_TRIGGER_BYTES = 1.2 * 1024 * 1024;
  const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/jpg", "image/pjpeg", "image/png", "image/webp"]);
  const ALLOWED_IMAGE_EXT_RE = /\.(jpe?g|png|webp)$/i;
  const TRANSPARENT_IMAGE_EXT_RE = /\.(png|webp)$/i;
  const fileCompressPromises = new WeakMap();
  const fileSelectionGen = new WeakMap();
  const processedFiles = new WeakSet();

  const isAllowedImageFile = (file) =>
    ALLOWED_IMAGE_TYPES.has(file.type) || (!file.type && ALLOWED_IMAGE_EXT_RE.test(file.name || ""));

  const prefersTransparency = (file) =>
    file.type === "image/png" ||
    file.type === "image/webp" ||
    (!file.type && TRANSPARENT_IMAGE_EXT_RE.test(file.name || ""));

  const nextFileSelectionGen = (input) => {
    const next = (fileSelectionGen.get(input) || 0) + 1;
    fileSelectionGen.set(input, next);
    return next;
  };

  const getOrCreateFileErrorEl = (input) => {
    if (input === playerPhotoInput) {
      const existing = document.getElementById("playerPhotoError");
      if (existing instanceof HTMLElement) return existing;
    }
    const next = input.nextElementSibling;
    if (next instanceof HTMLElement && next.dataset.uploadErrorFor === input.name) {
      return next;
    }
    const el = document.createElement("div");
    el.className = "ai-status-msg is-error";
    el.setAttribute("aria-live", "polite");
    el.dataset.uploadErrorFor = input.name || "file";
    el.hidden = true;
    input.insertAdjacentElement("afterend", el);
    return el;
  };

  const setFileError = (input, msg) => {
    const el = getOrCreateFileErrorEl(input);
    el.textContent = msg;
    el.hidden = !msg;
  };

  const compressImageFile = async (file, isSmallAsset) => {
    const maxEdge = isSmallAsset ? 900 : 1600;
    const imgUrl = URL.createObjectURL(file);
    try {
      const img = await new Promise((resolve, reject) => {
        const el = new Image();
        el.onload = () => resolve(el);
        el.onerror = () => reject(new Error("Could not decode image."));
        el.src = imgUrl;
      });
      const srcW = img.naturalWidth || img.width;
      const srcH = img.naturalHeight || img.height;
      if (srcW <= 0 || srcH <= 0) throw new Error("Invalid image dimensions.");
      const scale = Math.min(1, maxEdge / Math.max(srcW, srcH, 1));
      const dstW = Math.max(1, Math.round(srcW * scale));
      const dstH = Math.max(1, Math.round(srcH * scale));
      const canvas = document.createElement("canvas");
      canvas.width = dstW;
      canvas.height = dstH;
      const ctx = canvas.getContext("2d");
      if (!ctx) return file;

      const baseName = (file.name || "image").replace(/\.[^.]+$/, "") || "image";
      const toBlob = (mime, quality) =>
        new Promise((resolve) => canvas.toBlob((b) => resolve(b), mime, quality));

      if (prefersTransparency(file)) {
        ctx.drawImage(img, 0, 0, dstW, dstH);
        let webpWithinBudget = false;
        for (const quality of [0.85, 0.74, 0.62, 0.5]) {
          const blob = await toBlob("image/webp", quality);
          if (!blob) break;
          if (blob.size <= MAX_SERVER_SAFE_BYTES) {
            webpWithinBudget = true;
            if (blob.size < file.size) {
              return new File([blob], `${baseName}.webp`, {
                type: "image/webp",
                lastModified: Date.now(),
              });
            }
          }
        }
        if (webpWithinBudget) return file;
      }

      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(0, 0, dstW, dstH);
      ctx.drawImage(img, 0, 0, dstW, dstH);
      for (const quality of [0.85, 0.74, 0.62, 0.5]) {
        const blob = await toBlob("image/jpeg", quality);
        if (blob && blob.size <= MAX_SERVER_SAFE_BYTES) {
          return new File([blob], `${baseName}.jpg`, {
            type: "image/jpeg",
            lastModified: Date.now(),
          });
        }
        if (quality === 0.5 && blob && blob.size < file.size) {
          return new File([blob], `${baseName}.jpg`, {
            type: "image/jpeg",
            lastModified: Date.now(),
          });
        }
      }
      return file;
    } finally {
      URL.revokeObjectURL(imgUrl);
    }
  };

  const replaceInputFile = (input, newFile) => {
    if (typeof DataTransfer === "undefined") return false;
    try {
      const dt = new DataTransfer();
      dt.items.add(newFile);
      input.files = dt.files;
      return true;
    } catch {
      return false;
    }
  };

  let currentPhotoObjectUrl = "";

  const clearPlayerPhotoPreview = () => {
    if (currentPhotoObjectUrl) {
      URL.revokeObjectURL(currentPhotoObjectUrl);
      currentPhotoObjectUrl = "";
    }
    if (playerPhotoPreview instanceof HTMLElement) playerPhotoPreview.hidden = true;
    if (playerPhotoPreviewImg instanceof HTMLImageElement) playerPhotoPreviewImg.removeAttribute("src");
  };

  const showPlayerPhotoPreview = (file) => {
    if (!(playerPhotoPreview instanceof HTMLElement) || !(playerPhotoPreviewImg instanceof HTMLImageElement)) {
      return;
    }
    clearPlayerPhotoPreview();
    currentPhotoObjectUrl = URL.createObjectURL(file);
    playerPhotoPreviewImg.src = currentPhotoObjectUrl;
    playerPhotoPreview.hidden = false;
  };

  window.addEventListener("pagehide", () => clearPlayerPhotoPreview());

  const processFileInput = async (input, expectedGen = undefined) => {
    const myGen = expectedGen !== undefined ? expectedGen : nextFileSelectionGen(input);
    const file = input.files && input.files[0];
    if (!file) {
      setFileError(input, "");
      if (input === playerPhotoInput) clearPlayerPhotoPreview();
      return true;
    }
    const isStale = () =>
      fileSelectionGen.get(input) !== myGen || (input.files && input.files[0]) !== file;

    if (!isAllowedImageFile(file)) {
      input.value = "";
      if (input === playerPhotoInput) clearPlayerPhotoPreview();
      setFileError(input, "Please select a JPG, PNG, or WebP image file.");
      return false;
    }
    if (file.size > MAX_USER_IMAGE_BYTES) {
      const mb = (file.size / (1024 * 1024)).toFixed(1);
      input.value = "";
      if (input === playerPhotoInput) clearPlayerPhotoPreview();
      setFileError(input, `Image is ${mb} MB. Maximum allowed size is 7 MB.`);
      return false;
    }

    setFileError(input, "");
    const isSmallAsset = input.name === "photo" || input.name === "logo" || input === playerPhotoInput;
    let finalFile = file;
    let decodeFailed = false;
    if (file.size > COMPRESS_TRIGGER_BYTES) {
      try {
        const compressed = await compressImageFile(file, isSmallAsset);
        if (isStale()) return true;
        if (compressed.size < file.size && replaceInputFile(input, compressed)) {
          finalFile = compressed;
        }
      } catch {
        if (isStale()) return true;
        decodeFailed = true;
      }
    }
    if (finalFile.size > MAX_SERVER_SAFE_BYTES) {
      const mb = (finalFile.size / (1024 * 1024)).toFixed(1);
      input.value = "";
      if (input === playerPhotoInput) clearPlayerPhotoPreview();
      setFileError(
        input,
        decodeFailed
          ? `Could not read or optimize this image (${mb} MB). The file may be corrupted or unsupported — please choose a valid JPG, PNG, or WebP image.`
          : `Image remained ${mb} MB after optimization. Please choose a smaller JPG, PNG, or WebP image.`
      );
      return false;
    }
    processedFiles.add(finalFile);
    if (input === playerPhotoInput) showPlayerPhotoPreview(finalFile);
    return true;
  };

  const allFileInputs = Array.from(document.querySelectorAll('input[type="file"]')).filter(
    (el) => el instanceof HTMLInputElement
  );
  allFileInputs.forEach((input) => {
    input.addEventListener("change", () => {
      const gen = nextFileSelectionGen(input);
      const p = processFileInput(input, gen).finally(() => {
        if (fileCompressPromises.get(input) === p) {
          fileCompressPromises.delete(input);
        }
      });
      fileCompressPromises.set(input, p);
    });
  });

  // Safety guard on submit (also catches inputs associated via external form="id" attribute)
  document.addEventListener("submit", async (event) => {
    const form = event.target instanceof HTMLFormElement ? event.target : null;
    if (!form || form.dataset.uploadReady === "true") return;
    const inputs = allFileInputs.filter((inp) => inp.form === form && inp.files && inp.files.length > 0);
    if (inputs.length === 0) return;

    const getTotalSelectedBytes = () =>
      inputs.reduce(
        (sum, inp) => sum + Array.from(inp.files || []).reduce((s, f) => s + f.size, 0),
        0
      );

    const needsWait = inputs.some((inp) => {
      if (fileCompressPromises.has(inp)) return true;
      const f = inp.files && inp.files[0];
      if (!f) return false;
      if (!isAllowedImageFile(f) || f.size > MAX_USER_IMAGE_BYTES || f.size > MAX_SERVER_SAFE_BYTES) return true;
      return f.size > COMPRESS_TRIGGER_BYTES && !processedFiles.has(f);
    });
    const totalBefore = getTotalSelectedBytes();
    if (!needsWait && totalBefore <= MAX_COMBINED_UPLOAD_BYTES) return;

    event.preventDefault();
    if (form.dataset.uploadCompressing === "true") return;
    form.dataset.uploadCompressing = "true";

    const submitter =
      event.submitter instanceof HTMLButtonElement || event.submitter instanceof HTMLInputElement
        ? event.submitter
        : null;
    const submitBtn =
      submitter ||
      form.querySelector('button[type="submit"], input[type="submit"]') ||
      (form.id
        ? document.querySelector(
            `button[type="submit"][form="${cssEscape(form.id)}"], input[type="submit"][form="${cssEscape(form.id)}"]`
          )
        : null);
    const isInputBtn = submitBtn instanceof HTMLInputElement;
    const oldLabel = submitBtn instanceof HTMLButtonElement ? submitBtn.textContent : isInputBtn ? submitBtn.value : "";
    let btnRestored = false;
    const restoreSubmitBtn = () => {
      if (btnRestored || !needsWait || !(submitBtn instanceof HTMLButtonElement || isInputBtn)) return;
      btnRestored = true;
      submitBtn.disabled = false;
      if (isInputBtn) submitBtn.value = oldLabel;
      else submitBtn.textContent = oldLabel;
    };

    try {
      if (needsWait && (submitBtn instanceof HTMLButtonElement || isInputBtn)) {
        submitBtn.disabled = true;
        if (isInputBtn) submitBtn.value = "Optimizing image…";
        else submitBtn.textContent = "Optimizing image…";
      }

      let allOk = true;
      let firstBad = null;
      for (const inp of inputs) {
        const prev = fileCompressPromises.get(inp);
        const f = inp.files && inp.files[0];
        let ok = true;
        if (prev) {
          ok = await prev;
        } else if (f && (!processedFiles.has(f) || !isAllowedImageFile(f) || f.size > MAX_SERVER_SAFE_BYTES)) {
          ok = await processFileInput(inp);
        }
        if (!ok && allOk) {
          allOk = false;
          firstBad = inp;
        }
      }

      if (!allOk) {
        restoreSubmitBtn();
        if (firstBad) firstBad.scrollIntoView({ behavior: prefersReducedMotion ? "auto" : "smooth", block: "center" });
        return;
      }

      const finalTotalBytes = getTotalSelectedBytes();
      if (finalTotalBytes > MAX_COMBINED_UPLOAD_BYTES) {
        restoreSubmitBtn();
        const lastInput = inputs[inputs.length - 1];
        const totalMb = (finalTotalBytes / 1_000_000).toFixed(2);
        setFileError(
          lastInput,
          `Combined images are ${totalMb} MB, exceeding the 3.4 MB upload budget. Please choose smaller images.`
        );
        lastInput.scrollIntoView({ behavior: prefersReducedMotion ? "auto" : "smooth", block: "center" });
        return;
      }

      // Restore before requestSubmit so a disabled submitter is not skipped or omitted from form data
      restoreSubmitBtn();
      form.dataset.uploadReady = "true";
      if (typeof form.requestSubmit === "function") {
        form.requestSubmit(submitter || undefined);
      } else {
        form.submit();
      }
      window.setTimeout(() => {
        delete form.dataset.uploadReady;
      }, 500);
    } finally {
      delete form.dataset.uploadCompressing;
      restoreSubmitBtn();
    }
  });

  // Back button helper on branded error pages (CSP-safe)
  document.querySelectorAll("[data-go-back]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (window.history.length > 1) {
        window.history.back();
      } else {
        window.location.href = "/";
      }
    });
  });

  // 3. Staggered Scroll-Reveal Entrance
  const revealEls = Array.from(document.querySelectorAll(".reveal-on-scroll"));
  if ("IntersectionObserver" in window && !prefersReducedMotion && revealEls.length > 0) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08 }
    );
    revealEls.forEach((el) => observer.observe(el));
  } else {
    revealEls.forEach((el) => el.classList.add("is-visible"));
  }

  // 4. Mobile Nav Toggle + Escape & Outside-Click Dismissal + Nav Dropdown ARIA Sync
  const navToggle = document.getElementById("navMobileToggle");
  const navList = document.getElementById("navTabsList");
  const navWrapper = document.querySelector(".header-nav-wrapper");
  const closeMobileNav = () => {
    if (navList) navList.classList.remove("is-open");
    if (navToggle) navToggle.setAttribute("aria-expanded", "false");
  };
  if (navToggle && navList) {
    navToggle.addEventListener("click", () => {
      const open = navList.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("click", (e) => {
      if (!navList.classList.contains("is-open")) return;
      if (navWrapper && e.target instanceof Node && !navWrapper.contains(e.target)) {
        closeMobileNav();
      }
    });
  }

  document.querySelectorAll(".nav-item").forEach((navItem) => {
    const trigger = navItem.querySelector(":scope > .nav-link-trigger[aria-haspopup='true']");
    if (!trigger) return;
    const setExpanded = (val) => trigger.setAttribute("aria-expanded", String(val));
    navItem.addEventListener("mouseenter", () => setExpanded(true));
    navItem.addEventListener("mouseleave", () => setExpanded(false));
    navItem.addEventListener("focusin", () => setExpanded(true));
    navItem.addEventListener("focusout", (e) => {
      if (!(e.relatedTarget instanceof Node) || !navItem.contains(e.relatedTarget)) {
        setExpanded(false);
      }
    });
  });

  // 5. Hero Showcase Auto-Slider + Progress Bar + Pause/Play + Touch Swipe + Lazy Slide Images
  const sliderShell = document.getElementById("heroSlider");
  if (sliderShell) {
    const slides = Array.from(sliderShell.querySelectorAll(".hero-slide"));
    const dots = Array.from(sliderShell.querySelectorAll(".slider-dot"));
    const prevBtn = sliderShell.querySelector(".slider-arrow.prev");
    const nextBtn = sliderShell.querySelector(".slider-arrow.next");
    const pauseBtn = sliderShell.querySelector(".slider-pause-btn");
    const progressBar = sliderShell.querySelector(".slider-progress-bar");

    if (slides.length > 0) {
      let current = 0;
      const DURATION = 5500;
      let elapsedMs = 0;
      let lastTickTs = performance.now();
      let userPaused = prefersReducedMotion;
      let hoverPaused = false;
      let focusPaused = false;
      let sliderRaf = 0;

      const isPaused = () => userPaused || hoverPaused || focusPaused || document.hidden;

      const loadSlideImage = (slideEl) => {
        if (!slideEl) return;
        const img = slideEl.querySelector("img[data-src]");
        if (img instanceof HTMLImageElement && img.dataset.src) {
          img.src = img.dataset.src;
          img.removeAttribute("data-src");
        }
      };

      const stopSliderLoop = () => {
        if (sliderRaf) {
          window.cancelAnimationFrame(sliderRaf);
          sliderRaf = 0;
        }
      };

      const stepProgress = (now) => {
        sliderRaf = 0;
        if (isPaused() || slides.length <= 1) return;
        elapsedMs += Math.max(0, now - lastTickTs);
        lastTickTs = now;
        const pct = Math.min(100, (elapsedMs / DURATION) * 100);
        if (progressBar instanceof HTMLElement) progressBar.style.width = `${pct}%`;
        if (elapsedMs >= DURATION) {
          showSlide(current + 1);
          return;
        }
        sliderRaf = window.requestAnimationFrame(stepProgress);
      };

      const syncSliderLoop = () => {
        if (isPaused() || slides.length <= 1) {
          stopSliderLoop();
        } else if (!sliderRaf) {
          lastTickTs = performance.now();
          sliderRaf = window.requestAnimationFrame(stepProgress);
        }
      };

      const syncPauseButton = () => {
        if (!(pauseBtn instanceof HTMLButtonElement)) return;
        pauseBtn.setAttribute("aria-pressed", String(userPaused));
        pauseBtn.setAttribute("aria-label", userPaused ? "Play slideshow" : "Pause slideshow");
        const iconEl = pauseBtn.querySelector("[data-pause-icon]");
        const labelEl = pauseBtn.querySelector("[data-pause-label]");
        if (iconEl) iconEl.textContent = userPaused ? "▶" : "❚❚";
        if (labelEl) labelEl.textContent = userPaused ? "Play" : "Pause";
      };

      const showSlide = (idx) => {
        current = (idx + slides.length) % slides.length;
        loadSlideImage(slides[current]);
        loadSlideImage(slides[(current + 1) % slides.length]);
        slides.forEach((el, i) => el.classList.toggle("is-active", i === current));
        dots.forEach((el, i) => {
          const active = i === current;
          el.classList.toggle("is-active", active);
          el.setAttribute("aria-selected", String(active));
          el.setAttribute("tabindex", active ? "0" : "-1");
        });
        elapsedMs = 0;
        lastTickTs = performance.now();
        if (progressBar instanceof HTMLElement) progressBar.style.width = "0%";
        syncSliderLoop();
      };

      if (prevBtn) prevBtn.addEventListener("click", () => showSlide(current - 1));
      if (nextBtn) nextBtn.addEventListener("click", () => showSlide(current + 1));
      dots.forEach((dot, idx) => {
        dot.addEventListener("click", () => showSlide(idx));
        dot.addEventListener("keydown", (e) => {
          let nextIdx = -1;
          if (e.key === "ArrowRight") nextIdx = (idx + 1) % dots.length;
          else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + dots.length) % dots.length;
          else if (e.key === "Home") nextIdx = 0;
          else if (e.key === "End") nextIdx = dots.length - 1;
          if (nextIdx >= 0) {
            e.preventDefault();
            showSlide(nextIdx);
            dots[nextIdx].focus();
          }
        });
      });

      if (pauseBtn instanceof HTMLButtonElement) {
        syncPauseButton();
        pauseBtn.addEventListener("click", () => {
          userPaused = !userPaused;
          syncPauseButton();
          syncSliderLoop();
        });
      }

      sliderShell.addEventListener("mouseenter", () => { hoverPaused = true; stopSliderLoop(); });
      sliderShell.addEventListener("mouseleave", () => { hoverPaused = false; syncSliderLoop(); });
      sliderShell.addEventListener("focusin", () => { focusPaused = true; stopSliderLoop(); });
      sliderShell.addEventListener("focusout", (e) => {
        if (!(e.relatedTarget instanceof Node) || !sliderShell.contains(e.relatedTarget)) {
          focusPaused = false;
          syncSliderLoop();
        }
      });
      document.addEventListener("visibilitychange", syncSliderLoop);

      // Touch swipe support
      let swipeStartX = 0;
      let swipeStartY = 0;
      let swipeActive = false;
      sliderShell.addEventListener("pointerdown", (e) => {
        if (e.pointerType !== "touch" && e.pointerType !== "pen") return;
        swipeStartX = e.clientX;
        swipeStartY = e.clientY;
        swipeActive = true;
      }, { passive: true });
      sliderShell.addEventListener("pointerup", (e) => {
        if (!swipeActive) return;
        swipeActive = false;
        const dx = e.clientX - swipeStartX;
        const dy = e.clientY - swipeStartY;
        if (Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy)) {
          showSlide(dx < 0 ? current + 1 : current - 1);
        }
      }, { passive: true });
      sliderShell.addEventListener("pointercancel", () => { swipeActive = false; }, { passive: true });

      // Preload slide 2 lazily once DOM is ready
      if (slides.length > 1) loadSlideImage(slides[1]);
      syncSliderLoop();
    }
  }

  // 6. Smart Hover-Intent + Lazy-Loaded Desktop Nav Tree Flyouts
  const desktopHoverMQ = window.matchMedia("(min-width: 901px) and (hover: hover)");
  const dropdownItems = Array.from(document.querySelectorAll(".nav-dropdown-item"));
  const flyoutCache = new Map();
  const flyoutAbortControllers = new WeakMap();
  let closeTimer = null;
  let switchTimer = null;
  let activeFlyoutItem = null;

  const setFlyoutExpanded = (item, expanded) => {
    const subBtn = item.querySelector(".nav-sub-trigger[aria-haspopup='true']");
    if (subBtn) subBtn.setAttribute("aria-expanded", String(expanded));
  };

  const injectFlyoutHtml = (flyout, html) => {
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    // Strip duplicate ID so flyout never collides with page's #arenaTeamInspector
    tpl.content.querySelectorAll("[id='arenaTeamInspector']").forEach((node) => {
      node.removeAttribute("id");
      node.setAttribute("data-flyout-inspector", "true");
    });
    flyout.innerHTML = "";
    flyout.appendChild(tpl.content);
  };

  async function ensureFlyoutLoaded(item, division = "") {
    if (!desktopHoverMQ.matches) return;
    const flyout = item.querySelector(".nav-tree-flyout[data-lazy-flyout='true']");
    if (!(flyout instanceof HTMLElement)) return;
    const slug = flyout.getAttribute("data-event-slug") || item.getAttribute("data-event-slug") || "";
    if (!slug) return;
    const cacheKey = division ? `${slug}:${division}` : slug;
    if (!division && flyout.dataset.loadedKey === cacheKey) return;
    if (flyoutCache.has(cacheKey)) {
      const prevCtrl = flyoutAbortControllers.get(flyout);
      if (prevCtrl) prevCtrl.abort();
      delete flyout.dataset.loadingKey;
      flyout.setAttribute("aria-busy", "false");
      injectFlyoutHtml(flyout, flyoutCache.get(cacheKey));
      flyout.dataset.loadedKey = cacheKey;
      return;
    }
    if (flyout.dataset.loadingKey === cacheKey) return;
    const prevCtrl = flyoutAbortControllers.get(flyout);
    if (prevCtrl) prevCtrl.abort();
    const ctrl = new AbortController();
    flyoutAbortControllers.set(flyout, ctrl);
    flyout.dataset.loadingKey = cacheKey;
    flyout.setAttribute("aria-busy", "true");
    flyout.innerHTML = '<p class="flyout-loading">Loading bracket…</p>';
    try {
      const divQ = division ? `?division=${encodeURIComponent(division)}` : "";
      const resp = await fetch(`/partials/event/${encodeURIComponent(slug)}${divQ}`, {
        signal: ctrl.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const html = await resp.text();
      if (ctrl.signal.aborted) return;
      flyoutCache.set(cacheKey, html);
      injectFlyoutHtml(flyout, html);
      flyout.dataset.loadedKey = cacheKey;
    } catch (err) {
      if ((err && err.name === "AbortError") || ctrl.signal.aborted) return;
      renderInlineError(flyout, "Could not load bracket preview. Click the event to open it.");
    } finally {
      if (!ctrl.signal.aborted && flyoutAbortControllers.get(flyout) === ctrl) {
        delete flyout.dataset.loadingKey;
        flyout.setAttribute("aria-busy", "false");
      }
    }
  }

  function closeActiveFlyout() {
    if (activeFlyoutItem) {
      activeFlyoutItem.classList.remove("is-flyout-active");
      setFlyoutExpanded(activeFlyoutItem, false);
      activeFlyoutItem = null;
    }
  }

  function activateFlyout(item) {
    if (activeFlyoutItem && activeFlyoutItem !== item) {
      activeFlyoutItem.classList.remove("is-flyout-active");
      setFlyoutExpanded(activeFlyoutItem, false);
    }
    item.classList.add("is-flyout-active");
    setFlyoutExpanded(item, true);
    activeFlyoutItem = item;
    ensureFlyoutLoaded(item);
  }

  dropdownItems.forEach((item) => {
    const flyout = item.querySelector(".nav-tree-flyout");
    item.addEventListener("mouseenter", () => {
      if (closeTimer) { window.clearTimeout(closeTimer); closeTimer = null; }
      if (switchTimer) { window.clearTimeout(switchTimer); switchTimer = null; }
      if (!activeFlyoutItem || activeFlyoutItem === item) {
        activateFlyout(item);
      } else {
        switchTimer = window.setTimeout(() => activateFlyout(item), 110);
      }
    });
    item.addEventListener("focusin", () => {
      if (desktopHoverMQ.matches) activateFlyout(item);
    });
    item.addEventListener("mouseleave", () => {
      if (switchTimer) { window.clearTimeout(switchTimer); switchTimer = null; }
      closeTimer = window.setTimeout(() => {
        item.classList.remove("is-flyout-active");
        setFlyoutExpanded(item, false);
        if (activeFlyoutItem === item) activeFlyoutItem = null;
      }, 220);
    });
    if (flyout) {
      flyout.addEventListener("mouseenter", () => {
        if (closeTimer) { window.clearTimeout(closeTimer); closeTimer = null; }
        if (switchTimer) { window.clearTimeout(switchTimer); switchTimer = null; }
        activateFlyout(item);
      });
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    closeActiveFlyout();
    if (navList && navList.classList.contains("is-open")) {
      closeMobileNav();
      if (navToggle) navToggle.focus();
    }
    document.querySelectorAll(".nav-item > .nav-link-trigger[aria-expanded='true']").forEach((el) => {
      el.setAttribute("aria-expanded", "false");
    });
  });

  // 7. Same-Page Inline Event Stage, Custom Tab & Docked Tree Team Inspector
  const arenaStage = document.getElementById("arenaStage");
  const arenaStageContent = document.getElementById("arenaStageContent");
  let eventAbortController = null;
  const teamAbortControllers = new WeakMap();

  async function loadEventInPlace(slug, shouldScroll = true, division = "") {
    const isHomePage = Boolean(document.querySelector("[data-event-card]"));
    const pathMatch = window.location.pathname.match(/^\/events\/([^/]+)\/?$/);
    let currentSlug = "";
    if (pathMatch) {
      try {
        currentSlug = decodeURIComponent(pathMatch[1]);
      } catch {
        currentSlug = pathMatch[1];
      }
    }
    if (!arenaStageContent || (!isHomePage && slug !== currentSlug)) {
      const divQ = division ? `?division=${encodeURIComponent(division)}` : "";
      window.location.href = `/events/${encodeURIComponent(slug)}${divQ}`;
      return;
    }
    if (eventAbortController) eventAbortController.abort();
    eventAbortController = new AbortController();
    arenaStageContent.setAttribute("aria-busy", "true");
    try {
      const divQ = division ? `?division=${encodeURIComponent(division)}` : "";
      const resp = await fetch(`/partials/event/${encodeURIComponent(slug)}${divQ}`, {
        signal: eventAbortController.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      arenaStageContent.innerHTML = await resp.text();
      document.querySelectorAll("[data-event-card]").forEach((card) => {
        card.classList.toggle("is-selected", card.getAttribute("data-event-card") === slug);
      });
      closeMobileNav();
      if (shouldScroll && arenaStage) {
        arenaStage.scrollIntoView({ behavior: scrollBehavior, block: "start" });
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      renderInlineError(arenaStageContent, "Unable to load this event bracket right now. Please try again.");
    } finally {
      arenaStageContent.setAttribute("aria-busy", "false");
    }
  }

  function activateCustomTab(slug, shouldScroll = true) {
    const showcase = document.getElementById("tabShowcase");
    if (!showcase) {
      window.location.href = `/#tab-${encodeURIComponent(slug)}`;
      return;
    }
    showcase.querySelectorAll("[data-tab-pill]").forEach((btn) => {
      const active = btn.getAttribute("data-tab-pill") === slug;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
      btn.setAttribute("tabindex", active ? "0" : "-1");
    });
    showcase.querySelectorAll("[data-tab-panel]").forEach((panel) => {
      const active = panel.getAttribute("data-tab-panel") === slug;
      panel.classList.toggle("is-active", active);
      if (panel instanceof HTMLElement) panel.hidden = !active;
    });
    closeMobileNav();
    if (shouldScroll) {
      showcase.scrollIntoView({ behavior: scrollBehavior, block: "start" });
    }
  }

  const customTabShowcase = document.getElementById("tabShowcase");
  if (customTabShowcase) {
    const tabPills = Array.from(customTabShowcase.querySelectorAll('[role="tab"][data-tab-pill]'));
    tabPills.forEach((pill, idx) => {
      pill.addEventListener("keydown", (e) => {
        let nextIdx = -1;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabPills.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabPills.length) % tabPills.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = tabPills.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          const slug = tabPills[nextIdx].getAttribute("data-tab-pill") || "";
          activateCustomTab(slug, false);
          if (tabPills[nextIdx] instanceof HTMLElement) tabPills[nextIdx].focus();
        }
      });
    });
  }

  async function loadTeamIntoContainer(url, containerEl, scopeRoot, clickedTeamId, scrollToInspector = false) {
    if (!containerEl || typeof url !== "string" || !url.startsWith("/partials/") || url.startsWith("//")) return;
    const prevCtrl = teamAbortControllers.get(containerEl);
    if (prevCtrl) prevCtrl.abort();
    const ctrl = new AbortController();
    teamAbortControllers.set(containerEl, ctrl);
    containerEl.setAttribute("aria-busy", "true");
    try {
      const resp = await fetch(url, { signal: ctrl.signal });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      containerEl.innerHTML = await resp.text();
      if (scopeRoot && clickedTeamId) {
        scopeRoot.querySelectorAll(".is-active-team").forEach((el) => el.classList.remove("is-active-team"));
        const safeId = cssEscape(clickedTeamId);
        scopeRoot.querySelectorAll(`[data-team-id="${safeId}"]`).forEach((btn) => {
          const slot = btn.closest(".bt-team-slot") || btn;
          slot.classList.add("is-active-team");
        });
      }
      if (scrollToInspector && window.innerWidth < 1140) {
        containerEl.scrollIntoView({ behavior: scrollBehavior, block: "start" });
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      renderInlineError(containerEl, "Could not load team details right now. Please try again.");
    } finally {
      containerEl.setAttribute("aria-busy", "false");
    }
  }

  document.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (!target) return;

    const eventTrigger = target.closest("[data-load-event]");
    if (eventTrigger) {
      e.preventDefault();
      const flyoutParent = eventTrigger.closest(".nav-tree-flyout");
      const division = eventTrigger.getAttribute("data-division") || "";
      if (flyoutParent && division) {
        const dropItem = flyoutParent.closest(".nav-dropdown-item");
        if (dropItem) {
          ensureFlyoutLoaded(dropItem, division);
          return;
        }
      }
      loadEventInPlace(eventTrigger.getAttribute("data-load-event"), true, division);
      return;
    }

    const tabTrigger = target.closest("[data-select-tab]");
    if (tabTrigger) {
      e.preventDefault();
      activateCustomTab(tabTrigger.getAttribute("data-select-tab"), true);
      return;
    }

    const financeTrigger = target.closest("[data-scroll-finance]");
    if (financeTrigger) {
      const fin = document.getElementById("financeStage");
      if (fin) {
        e.preventDefault();
        closeMobileNav();
        fin.scrollIntoView({ behavior: scrollBehavior, block: "start" });
      }
      return;
    }

    const flyoutBtn = target.closest("[data-flyout-team-url]");
    if (flyoutBtn) {
      e.preventDefault();
      const flyoutRoot = flyoutBtn.closest(".nav-tree-flyout");
      const inspector = flyoutRoot ? flyoutRoot.querySelector("[data-flyout-inspector]") : null;
      loadTeamIntoContainer(
        flyoutBtn.getAttribute("data-flyout-team-url"),
        inspector,
        flyoutRoot,
        flyoutBtn.getAttribute("data-team-id"),
        false
      );
      return;
    }

    const teamStatsTrigger = target.closest("[data-team-stats-url]");
    if (teamStatsTrigger) {
      e.preventDefault();
      const flyoutRoot = teamStatsTrigger.closest(".nav-tree-flyout");
      if (flyoutRoot) {
        const flyoutInspector = flyoutRoot.querySelector("[data-flyout-inspector]");
        loadTeamIntoContainer(
          teamStatsTrigger.getAttribute("data-team-stats-url"),
          flyoutInspector,
          flyoutRoot,
          teamStatsTrigger.getAttribute("data-team-id"),
          false
        );
        return;
      }
      const mainInspector = document.getElementById("arenaTeamInspector");
      const mainRoot = document.getElementById("arenaStageContent");
      loadTeamIntoContainer(
        teamStatsTrigger.getAttribute("data-team-stats-url"),
        mainInspector,
        mainRoot,
        teamStatsTrigger.getAttribute("data-team-id"),
        true
      );
    }
  });

  // 8. Admin Tab Page Content AI Enhance + Undo
  const aiUndoStacks = new WeakMap();
  document.addEventListener("click", async (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (!target) return;

    const enhanceBtn = target.closest("[data-ai-enhance]");
    if (enhanceBtn instanceof HTMLButtonElement) {
      const scope = enhanceBtn.closest("[data-ai-scope]");
      const textarea = scope ? scope.querySelector("textarea") : null;
      if (!(textarea instanceof HTMLTextAreaElement)) return;
      const titleInput = scope.querySelector('input[name="title"]');
      const parentForm = enhanceBtn.form || scope.closest("form");
      const csrfInput =
        scope.querySelector('input[name="csrf_token"][data-admin-csrf]') ||
        (parentForm ? parentForm.querySelector('input[name="csrf_token"][data-admin-csrf]') : null) ||
        scope.querySelector('input[name="csrf_token"]') ||
        (parentForm ? parentForm.querySelector('input[name="csrf_token"]') : null) ||
        document.getElementById("adminCsrfToken") ||
        document.querySelector("input[data-admin-csrf]");
      const undoBtn = scope.querySelector("[data-ai-undo]");
      const statusEl = scope.querySelector("[data-ai-status]");
      const mode = enhanceBtn.dataset.aiMode || "tab";
      const title =
        enhanceBtn.dataset.aiTitle ||
        (titleInput instanceof HTMLInputElement ? titleInput.value : "");

      const draft = textarea.value.trim();
      if (!draft) {
        if (statusEl) {
          statusEl.textContent = "Please write some draft content first before clicking AI Enhance.";
          statusEl.className = "ai-status-msg is-error";
        }
        textarea.focus();
        return;
      }

      const prevText = textarea.value;
      const origLabel = enhanceBtn.textContent;
      enhanceBtn.disabled = true;
      enhanceBtn.textContent = "Enhancing...";
      if (statusEl) {
        statusEl.textContent = "Polishing grammar and structure...";
        statusEl.className = "ai-status-msg";
      }

      try {
        const resp = await fetch("/admin/tabs/ai-enhance", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({
            title,
            content: prevText,
            mode,
            csrf_token: csrfInput instanceof HTMLInputElement ? csrfInput.value : "",
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data.enhanced_content) {
          throw new Error(data.detail || `Enhance failed (HTTP ${resp.status})`);
        }
        const stack = aiUndoStacks.get(textarea) || [];
        stack.push(prevText);
        aiUndoStacks.set(textarea, stack);
        textarea.value = data.enhanced_content;
        if (undoBtn instanceof HTMLElement) undoBtn.hidden = false;
        if (statusEl) {
          statusEl.textContent =
            mode === "ticker"
              ? "Enhanced! Review above, click Undo to revert, or Save Scrolling Marquee."
              : "Enhanced! Review above, click Undo to revert, or Save/Add Tab.";
          statusEl.className = "ai-status-msg is-success";
        }
      } catch (err) {
        if (statusEl) {
          statusEl.textContent = err instanceof Error ? err.message : "Could not enhance text right now.";
          statusEl.className = "ai-status-msg is-error";
        }
      } finally {
        enhanceBtn.disabled = false;
        enhanceBtn.textContent = origLabel;
      }
      return;
    }

    const undoBtn = target.closest("[data-ai-undo]");
    if (undoBtn instanceof HTMLButtonElement) {
      const scope = undoBtn.closest("[data-ai-scope]");
      const textarea = scope ? scope.querySelector("textarea") : null;
      const statusEl = scope ? scope.querySelector("[data-ai-status]") : null;
      if (!(textarea instanceof HTMLTextAreaElement)) return;
      const stack = aiUndoStacks.get(textarea) || [];
      if (stack.length > 0) {
        textarea.value = stack.pop();
        aiUndoStacks.set(textarea, stack);
      }
      undoBtn.hidden = stack.length === 0;
      if (statusEl) {
        statusEl.textContent = "Reverted to your previous draft.";
        statusEl.className = "ai-status-msg";
      }
    }
  });

  if (window.location.hash.startsWith("#arena-")) {
    loadEventInPlace(window.location.hash.replace("#arena-", ""), true);
  } else if (window.location.hash.startsWith("#tab-")) {
    activateCustomTab(window.location.hash.replace("#tab-", ""), true);
  }

  // 9. Admin Usability Helpers: Delete Confirmations, Live Squad Filter & Dynamic Category List
  document.addEventListener(
    "submit",
    (e) => {
      const form = e.target instanceof HTMLFormElement ? e.target : null;
      if (!form || !form.hasAttribute("data-confirm")) return;
      const msg = form.getAttribute("data-confirm") || "Are you sure?";
      if (!window.confirm(msg)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    },
    true
  );

  document.querySelectorAll("[data-filter-input]").forEach((inputEl) => {
    if (!(inputEl instanceof HTMLInputElement)) return;
    const gridId = inputEl.getAttribute("data-filter-input") || "";
    const gridEl = gridId ? document.getElementById(gridId) : null;
    if (!gridEl) return;
    const emptyMsgEl = gridId === "manageSquadGrid" ? document.getElementById("squadFilterEmpty") : null;
    inputEl.addEventListener("input", () => {
      const term = inputEl.value.trim().toLowerCase();
      let visibleCount = 0;
      gridEl.querySelectorAll("[data-filter-item]").forEach((item) => {
        if (!(item instanceof HTMLElement)) return;
        const hay = (item.getAttribute("data-search-text") || "").toLowerCase();
        const hide = Boolean(term && !hay.includes(term));
        item.hidden = hide;
        if (!hide) visibleCount += 1;
      });
      if (emptyMsgEl instanceof HTMLElement) {
        emptyMsgEl.hidden = visibleCount > 0;
      }
    });
  });

  const wizardEventSelect = document.querySelector("[data-wizard-event]");
  const wizardDivisionSelect = document.querySelector("[data-wizard-division]");
  if (
    wizardEventSelect instanceof HTMLSelectElement &&
    wizardDivisionSelect instanceof HTMLSelectElement
  ) {
    let divMap = {};
    try {
      divMap = JSON.parse(wizardEventSelect.getAttribute("data-event-divisions-json") || "{}");
    } catch {
      divMap = {};
    }
    const syncWizardDivisions = () => {
      const opts = divMap[wizardEventSelect.value];
      if (!Array.isArray(opts) || opts.length === 0) return;
      const prev = wizardDivisionSelect.value;
      wizardDivisionSelect.innerHTML = "";
      opts.forEach(([val, label]) => {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = label;
        if (val === prev) opt.selected = true;
        wizardDivisionSelect.appendChild(opt);
      });
    };
    wizardEventSelect.addEventListener("change", syncWizardDivisions);
    syncWizardDivisions();
  }

  // 10. Manage Squad Quick-Pick Captain / Vice-Captain Sync
  const manageSquadGrid = document.getElementById("manageSquadGrid");
  const squadCapSelect = document.getElementById("squad_cap_id");
  const squadVcSelect = document.getElementById("squad_vc_id");
  if (
    manageSquadGrid instanceof HTMLElement &&
    squadCapSelect instanceof HTMLSelectElement &&
    squadVcSelect instanceof HTMLSelectElement
  ) {
    const syncSquadRoleUI = () => {
      const capId = squadCapSelect.value;
      const vcId = squadVcSelect.value;

      manageSquadGrid.querySelectorAll("[data-squad-pick-role]").forEach((btn) => {
        if (!(btn instanceof HTMLButtonElement)) return;
        const pid = btn.getAttribute("data-player-id") || "";
        const role = btn.getAttribute("data-squad-pick-role");
        const isCap = role === "captain" && Boolean(capId) && pid === capId;
        const isVc = role === "vice_captain" && Boolean(vcId) && pid === vcId;
        btn.classList.toggle("is-active-cap", isCap);
        btn.classList.toggle("is-active-vc", isVc);
        btn.setAttribute("aria-pressed", String(isCap || isVc));
      });

      manageSquadGrid.querySelectorAll(".wizard-player-card-squad").forEach((card) => {
        if (!(card instanceof HTMLElement)) return;
        const pid = card.getAttribute("data-player-id") || "";
        card.classList.toggle("is-captain", Boolean(capId) && pid === capId);
        card.classList.toggle("is-vice-captain", Boolean(vcId) && pid === vcId);
      });
    };

    const ensureSquadPlayerChecked = (playerId) => {
      if (!playerId) return;
      const chk = Array.from(
        manageSquadGrid.querySelectorAll('input[type="checkbox"][name="player_ids"]')
      ).find((el) => el instanceof HTMLInputElement && el.value === playerId);
      if (chk instanceof HTMLInputElement) chk.checked = true;
    };

    manageSquadGrid.addEventListener("click", (e) => {
      const target = e.target instanceof Element ? e.target : null;
      const pickBtn = target ? target.closest("[data-squad-pick-role]") : null;
      if (!(pickBtn instanceof HTMLButtonElement)) return;
      e.preventDefault();
      const role = pickBtn.getAttribute("data-squad-pick-role");
      const playerId = pickBtn.getAttribute("data-player-id") || "";
      if (!playerId) return;

      if (role === "captain") {
        if (squadCapSelect.value === playerId) {
          squadCapSelect.value = "";
        } else {
          squadCapSelect.value = playerId;
          if (squadVcSelect.value === playerId) squadVcSelect.value = "";
          ensureSquadPlayerChecked(playerId);
        }
      } else if (role === "vice_captain") {
        if (squadVcSelect.value === playerId) {
          squadVcSelect.value = "";
        } else {
          squadVcSelect.value = playerId;
          if (squadCapSelect.value === playerId) squadCapSelect.value = "";
          ensureSquadPlayerChecked(playerId);
        }
      }
      syncSquadRoleUI();
    });

    manageSquadGrid.addEventListener("change", (e) => {
      const chk = e.target instanceof HTMLInputElement ? e.target : null;
      if (!chk || chk.name !== "player_ids") return;
      if (!chk.checked) {
        if (squadCapSelect.value === chk.value) squadCapSelect.value = "";
        if (squadVcSelect.value === chk.value) squadVcSelect.value = "";
      }
      syncSquadRoleUI();
    });

    squadCapSelect.addEventListener("change", () => {
      if (squadCapSelect.value) {
        if (squadVcSelect.value === squadCapSelect.value) squadVcSelect.value = "";
        ensureSquadPlayerChecked(squadCapSelect.value);
      }
      syncSquadRoleUI();
    });

    squadVcSelect.addEventListener("change", () => {
      if (squadVcSelect.value) {
        if (squadCapSelect.value === squadVcSelect.value) squadCapSelect.value = "";
        ensureSquadPlayerChecked(squadVcSelect.value);
      }
      syncSquadRoleUI();
    });

    syncSquadRoleUI();
  }

  // 11. Step 1 Multi-Event Selector & Step 2 Gender Radio Pill Sync
  const genderRadios = Array.from(
    document.querySelectorAll('.gender-choice-pill input[type="radio"][name="gender"]')
  ).filter((el) => el instanceof HTMLInputElement);
  if (genderRadios.length > 0) {
    const syncGenderPills = () => {
      genderRadios.forEach((radio) => {
        const pill = radio.closest(".gender-choice-pill");
        if (pill instanceof HTMLElement) {
          pill.classList.toggle("is-active", radio.checked);
        }
      });
    };
    genderRadios.forEach((radio) => radio.addEventListener("change", syncGenderPills));
    syncGenderPills();
  }

  const multiSelectForm = document.getElementById("multiEventSelectForm");
  if (multiSelectForm instanceof HTMLFormElement) {
    const checkboxes = Array.from(
      multiSelectForm.querySelectorAll('input[type="checkbox"][data-multi-event-check]')
    ).filter((el) => el instanceof HTMLInputElement);
    const counterEl = document.getElementById("multiEventCounter");
    const hintEl = document.getElementById("multiEventHint");
    const continueBtn = document.getElementById("multiEventContinueBtn");

    const parsedMaxNew = Number.parseInt(multiSelectForm.getAttribute("data-max-new") || "8", 10);
    const parsedMaxTotal = Number.parseInt(multiSelectForm.getAttribute("data-max-total") || "8", 10);
    const maxNew = Number.isNaN(parsedMaxNew) ? 8 : Math.max(0, parsedMaxNew);
    const maxTotal = Number.isNaN(parsedMaxTotal) ? 8 : Math.max(1, parsedMaxTotal);
    const lockedGender = (multiSelectForm.getAttribute("data-locked-gender") || "").trim().toLowerCase();
    const genderHidden = multiSelectForm.querySelector('input[type="hidden"][name="gender"]');
    const activeFilterGender = genderHidden instanceof HTMLInputElement ? genderHidden.value.trim().toLowerCase() : "";

    const getAllowedGenders = (cb) =>
      (cb.getAttribute("data-ev-genders") || "boys,girls")
        .split(",")
        .map((g) => g.trim().toLowerCase())
        .filter(Boolean);

    const computeCompatibleGenders = (checkedBoxes) => {
      const baseGender =
        lockedGender === "boys" || lockedGender === "girls"
          ? [lockedGender]
          : activeFilterGender === "boys" || activeFilterGender === "girls"
            ? [activeFilterGender]
            : ["boys", "girls"];
      const allowed = new Set(baseGender);
      checkedBoxes.forEach((cb) => {
        const gs = new Set(getAllowedGenders(cb));
        Array.from(allowed).forEach((g) => {
          if (!gs.has(g)) allowed.delete(g);
        });
      });
      return allowed;
    };

    const showHint = (message) => {
      if (!(hintEl instanceof HTMLElement)) return;
      hintEl.textContent = message;
      hintEl.hidden = !message;
    };

    const syncMultiSelection = (transientMsg = "") => {
      const checkedBoxes = checkboxes.filter((cb) => cb.checked);
      const allowedSet = computeCompatibleGenders(checkedBoxes);
      const limitReached = maxNew > 0 && checkedBoxes.length >= maxNew;

      checkboxes.forEach((cb) => {
        const card = cb.closest(".event-card");
        const gs = getAllowedGenders(cb);
        const genderConflict = !cb.checked && allowedSet.size > 0 && !gs.some((g) => allowedSet.has(g));
        const isOverLimit = !cb.checked && (maxNew <= 0 || limitReached);

        cb.disabled = !cb.checked && (genderConflict || isOverLimit);
        if (card instanceof HTMLElement) {
          card.classList.toggle("is-multi-selected", cb.checked);
          card.classList.toggle("is-gender-conflict", genderConflict);
          card.classList.toggle("is-limit-disabled", !genderConflict && isOverLimit);
        }
      });

      if (counterEl instanceof HTMLElement) {
        if (maxNew <= 0) {
          counterEl.textContent = `Maximum ${maxTotal} / ${maxTotal} events registered under your single login.`;
        } else if (checkedBoxes.length === 0) {
          counterEl.textContent = `Select up to ${maxNew} event(s) (Max ${maxTotal} per student under 1 Login)`;
        } else {
          const names = checkedBoxes.map((cb) => cb.getAttribute("data-ev-name") || cb.value);
          const divNote =
            allowedSet.size === 1
              ? ` • ${allowedSet.has("boys") ? "Boys" : "Girls"} Division`
              : "";
          counterEl.textContent = `${checkedBoxes.length} / ${maxNew} selected${divNote}: ${names.join(", ")}`;
        }
      }

      if (transientMsg) {
        showHint(transientMsg);
      } else if (allowedSet.size === 0) {
        showHint("Boys-only and Girls-only events cannot be mixed in the same registration.");
      } else if (
        checkedBoxes.some((cb) => getAllowedGenders(cb).length === 1) &&
        checkboxes.some((cb) => !cb.checked && !getAllowedGenders(cb).some((g) => allowedSet.has(g)))
      ) {
        const onlyLabel = allowedSet.has("boys") ? "Boys-only" : "Girls-only";
        showHint(`${onlyLabel} event selected — opposite-division events are disabled.`);
      } else if (limitReached) {
        showHint(
          `Selection limit reached (${maxNew} remaining slot${maxNew === 1 ? "" : "s"} out of ${maxTotal} max).`
        );
      } else {
        showHint("");
      }

      if (continueBtn instanceof HTMLButtonElement) {
        const canSubmit =
          maxNew > 0 &&
          checkedBoxes.length > 0 &&
          allowedSet.size > 0 &&
          checkedBoxes.length <= maxNew;
        continueBtn.disabled = !canSubmit;
        if (checkedBoxes.length === 1) {
          continueBtn.textContent = "Continue with 1 Selected Event →";
        } else if (checkedBoxes.length > 1) {
          continueBtn.textContent = `Continue with ${checkedBoxes.length} Selected Events →`;
        } else {
          continueBtn.textContent = "Continue with Selected Events →";
        }
      }
    };

    multiSelectForm.addEventListener("change", (e) => {
      const cb = e.target instanceof HTMLInputElement ? e.target : null;
      if (!cb || !cb.hasAttribute("data-multi-event-check")) return;

      const checkedBoxes = checkboxes.filter((el) => el.checked);
      if (checkedBoxes.length > maxNew) {
        cb.checked = false;
        syncMultiSelection(`You can select at most ${maxNew} event(s) (${maxTotal} max per student).`);
        return;
      }
      if (computeCompatibleGenders(checkedBoxes).size === 0) {
        cb.checked = false;
        syncMultiSelection("Boys-only and Girls-only events cannot be mixed together.");
        return;
      }
      syncMultiSelection();
    });

    multiSelectForm.addEventListener("submit", (e) => {
      const checkedBoxes = checkboxes.filter((el) => el.checked);
      if (maxNew <= 0 || checkedBoxes.length === 0) {
        e.preventDefault();
        syncMultiSelection("Please select at least 1 event above to continue.");
        return;
      }
      if (checkedBoxes.length > maxNew) {
        e.preventDefault();
        syncMultiSelection(`Please select no more than ${maxNew} event(s).`);
        return;
      }
      if (computeCompatibleGenders(checkedBoxes).size === 0) {
        e.preventDefault();
        syncMultiSelection("Boys-only and Girls-only events cannot be mixed together.");
      }
    });

    syncMultiSelection();
    window.addEventListener("pageshow", () => syncMultiSelection());
  }
});
