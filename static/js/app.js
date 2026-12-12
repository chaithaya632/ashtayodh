document.addEventListener("DOMContentLoaded", () => {
  const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // 0. Ensure silent looping background video plays smoothly & pauses when hidden
  const bgVideo = document.getElementById("epicBgVideo");
  if (bgVideo instanceof HTMLVideoElement) {
    bgVideo.muted = true;
    bgVideo.defaultMuted = true;
    if (prefersReducedMotion) {
      bgVideo.pause();
    } else {
      bgVideo.play().catch(() => {});
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) bgVideo.pause();
        else bgVideo.play().catch(() => {});
      });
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
        if (!document.hidden) {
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
        }
        rafId = window.requestAnimationFrame(tick);
      };
      rafId = window.requestAnimationFrame(tick);
      window.addEventListener("beforeunload", () => window.cancelAnimationFrame(rafId));
    }
  }

  // 2. Museum Vitrine Pointer Light Refraction + Ember Trail & Click Burst FX
  if (!prefersReducedMotion) {
    const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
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

    document.addEventListener(
      "pointermove",
      (e) => {
        const panel = e.target instanceof Element ? e.target.closest(".glass-panel") : null;
        if (panel instanceof HTMLElement) {
          const rect = panel.getBoundingClientRect();
          panel.style.setProperty("--mx", `${e.clientX - rect.left}px`);
          panel.style.setProperty("--my", `${e.clientY - rect.top}px`);
        }

        if (e.pointerType !== "mouse" && !finePointer) return;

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

  // 2b. Lightweight Same-Origin Prefetch on Hover/Touch + Player Photo Preview
  const prefetchedUrls = new Set();
  const prefetchLink = (anchor) => {
    if (!(anchor instanceof HTMLAnchorElement)) return;
    const href = anchor.getAttribute("href") || "";
    if (!href.startsWith("/") || href.startsWith("//") || href.startsWith("/#")) return;
    if (
      href.startsWith("/admin/logout") ||
      href.startsWith("/player/logout") ||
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

  const playerPhotoInput = document.getElementById("photo");
  const playerPhotoPreview = document.getElementById("playerPhotoPreview");
  const playerPhotoPreviewImg = document.getElementById("playerPhotoPreviewImg");
  if (
    playerPhotoInput instanceof HTMLInputElement &&
    playerPhotoPreview instanceof HTMLElement &&
    playerPhotoPreviewImg instanceof HTMLImageElement
  ) {
    playerPhotoInput.addEventListener("change", () => {
      const file = playerPhotoInput.files && playerPhotoInput.files[0];
      if (!file) {
        playerPhotoPreview.hidden = true;
        playerPhotoPreviewImg.removeAttribute("src");
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        if (typeof reader.result === "string") {
          playerPhotoPreviewImg.src = reader.result;
          playerPhotoPreview.hidden = false;
        }
      };
      reader.readAsDataURL(file);
    });
  }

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

  // 4. Mobile Nav Toggle
  const navToggle = document.getElementById("navMobileToggle");
  const navList = document.getElementById("navTabsList");
  if (navToggle && navList) {
    navToggle.addEventListener("click", () => {
      const open = navList.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(open));
    });
  }

  // 5. Hero Showcase Auto-Slider + Progress Bar
  const sliderShell = document.getElementById("heroSlider");
  if (sliderShell) {
    const slides = Array.from(sliderShell.querySelectorAll(".hero-slide"));
    const dots = Array.from(sliderShell.querySelectorAll(".slider-dot"));
    const prevBtn = sliderShell.querySelector(".slider-arrow.prev");
    const nextBtn = sliderShell.querySelector(".slider-arrow.next");
    const progressBar = sliderShell.querySelector(".slider-progress-bar");

    if (slides.length > 0) {
      let current = 0;
      const DURATION = 5500;
      let startTs = performance.now();
      let paused = false;

      const showSlide = (idx) => {
        current = (idx + slides.length) % slides.length;
        slides.forEach((el, i) => el.classList.toggle("is-active", i === current));
        dots.forEach((el, i) => el.classList.toggle("is-active", i === current));
        startTs = performance.now();
        if (progressBar instanceof HTMLElement) progressBar.style.width = "0%";
      };

      const stepProgress = (now) => {
        if (!paused && slides.length > 1) {
          const elapsed = now - startTs;
          const pct = Math.min(100, (elapsed / DURATION) * 100);
          if (progressBar instanceof HTMLElement) progressBar.style.width = `${pct}%`;
          if (elapsed >= DURATION) showSlide(current + 1);
        }
        window.requestAnimationFrame(stepProgress);
      };

      if (prevBtn) prevBtn.addEventListener("click", () => showSlide(current - 1));
      if (nextBtn) nextBtn.addEventListener("click", () => showSlide(current + 1));
      dots.forEach((dot, idx) => dot.addEventListener("click", () => showSlide(idx)));

      sliderShell.addEventListener("mouseenter", () => { paused = true; });
      sliderShell.addEventListener("mouseleave", () => {
        paused = false;
        startTs = performance.now();
      });

      if (!prefersReducedMotion && slides.length > 1) {
        window.requestAnimationFrame(stepProgress);
      }
    }
  }

  // 6. Smart Hover-Intent for Events Dropdown -> Transparent Tree Flyout
  const dropdownItems = Array.from(document.querySelectorAll(".nav-dropdown-item"));
  let closeTimer = null;
  let switchTimer = null;
  let activeFlyoutItem = null;

  function activateFlyout(item) {
    if (activeFlyoutItem && activeFlyoutItem !== item) {
      activeFlyoutItem.classList.remove("is-flyout-active");
    }
    item.classList.add("is-flyout-active");
    activeFlyoutItem = item;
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
    item.addEventListener("mouseleave", () => {
      if (switchTimer) { window.clearTimeout(switchTimer); switchTimer = null; }
      closeTimer = window.setTimeout(() => {
        item.classList.remove("is-flyout-active");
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

  // 7. Same-Page Inline Event Stage, Custom Tab & Docked Tree Team Inspector
  const arenaStage = document.getElementById("arenaStage");
  const arenaStageContent = document.getElementById("arenaStageContent");

  async function loadEventInPlace(slug, shouldScroll = true, division = "") {
    if (!arenaStageContent) {
      const divQ = division ? `?division=${encodeURIComponent(division)}` : "";
      window.location.href = `/events/${encodeURIComponent(slug)}${divQ}`;
      return;
    }
    try {
      const divQ = division ? `?division=${encodeURIComponent(division)}` : "";
      const resp = await fetch(`/partials/event/${encodeURIComponent(slug)}${divQ}`);
      if (!resp.ok) return;
      arenaStageContent.innerHTML = await resp.text();
      document.querySelectorAll("[data-event-card]").forEach((card) => {
        card.classList.toggle("is-selected", card.getAttribute("data-event-card") === slug);
      });
      if (navList) navList.classList.remove("is-open");
      if (shouldScroll && arenaStage) {
        arenaStage.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (err) {
      console.error("Failed to load event stage:", err);
    }
  }

  function activateCustomTab(slug, shouldScroll = true) {
    const showcase = document.getElementById("tabShowcase");
    if (!showcase) {
      window.location.href = `/#tab-${encodeURIComponent(slug)}`;
      return;
    }
    showcase.querySelectorAll("[data-tab-pill]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-tab-pill") === slug);
    });
    showcase.querySelectorAll("[data-tab-panel]").forEach((panel) => {
      panel.classList.toggle("is-active", panel.getAttribute("data-tab-panel") === slug);
    });
    if (navList) navList.classList.remove("is-open");
    if (shouldScroll) {
      showcase.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  async function loadTeamIntoContainer(url, containerEl, scopeRoot, clickedTeamId) {
    if (!containerEl) return;
    try {
      const resp = await fetch(url);
      if (!resp.ok) return;
      containerEl.innerHTML = await resp.text();
      if (scopeRoot && clickedTeamId) {
        scopeRoot.querySelectorAll(".is-active-team").forEach((el) => el.classList.remove("is-active-team"));
        scopeRoot.querySelectorAll(`[data-team-id="${clickedTeamId}"]`).forEach((btn) => {
          const slot = btn.closest(".bt-team-slot") || btn;
          slot.classList.add("is-active-team");
        });
      }
    } catch (err) {
      console.error("Failed to load team details:", err);
    }
  }

  document.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (!target) return;

    const eventTrigger = target.closest("[data-load-event]");
    if (eventTrigger) {
      e.preventDefault();
      loadEventInPlace(
        eventTrigger.getAttribute("data-load-event"),
        true,
        eventTrigger.getAttribute("data-division") || ""
      );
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
        if (navList) navList.classList.remove("is-open");
        fin.scrollIntoView({ behavior: "smooth", block: "start" });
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
        flyoutBtn.getAttribute("data-team-id")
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
          teamStatsTrigger.getAttribute("data-team-id")
        );
        return;
      }
      const mainInspector = document.getElementById("arenaTeamInspector");
      const mainRoot = document.getElementById("arenaStageContent");
      loadTeamIntoContainer(
        teamStatsTrigger.getAttribute("data-team-stats-url"),
        mainInspector,
        mainRoot,
        teamStatsTrigger.getAttribute("data-team-id")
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
    inputEl.addEventListener("input", () => {
      const term = inputEl.value.trim().toLowerCase();
      gridEl.querySelectorAll("[data-filter-item]").forEach((item) => {
        if (!(item instanceof HTMLElement)) return;
        const hay = (item.getAttribute("data-search-text") || "").toLowerCase();
        item.hidden = Boolean(term && !hay.includes(term));
      });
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

    const parsedMaxNew = Number.parseInt(multiSelectForm.getAttribute("data-max-new") || "3", 10);
    const parsedMaxTotal = Number.parseInt(multiSelectForm.getAttribute("data-max-total") || "3", 10);
    const maxNew = Number.isNaN(parsedMaxNew) ? 3 : Math.max(0, parsedMaxNew);
    const maxTotal = Number.isNaN(parsedMaxTotal) ? 3 : Math.max(1, parsedMaxTotal);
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
