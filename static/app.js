(() => {
  "use strict";

  const SESSION_KEY = "movie_buddy_session_v1";
  const SHORTLIST_KEY = "movie_buddy_shortlist_v1";

  const state = {
    context: { last_filters: {}, last_picks: [], last_query: "", offset: 0 },
    shortlist: [],
    muted: false,
    handsFree: false,
    listening: false,
    abortCtrl: null,
  };

  const el = {
    hero: document.getElementById("heroSection"),
    form: document.getElementById("chatForm"),
    input: document.getElementById("chatInput"),
    sendBtn: document.getElementById("sendBtn"),
    micBtn: document.getElementById("micBtn"),
    orbLabel: document.getElementById("orbLabel"),
    voiceNotice: document.getElementById("voiceNotice"),
    langSelect: document.getElementById("langSelect"),
    handsFreeBtn: document.getElementById("handsFreeBtn"),
    muteBtn: document.getElementById("muteBtn"),
    speedSelect: document.getElementById("speedSelect"),
    stopSpeakBtn: document.getElementById("stopSpeakBtn"),
    themeBtn: document.getElementById("themeBtn"),
    statusStrip: document.getElementById("statusStrip"),
    traceSteps: document.getElementById("traceSteps"),
    modeBadge: document.getElementById("modeBadge"),
    vibeBoard: document.getElementById("vibeBoard"),
    resultsStage: document.getElementById("resultsStage"),
    followUps: document.getElementById("followUps"),
    shortlistTray: document.getElementById("shortlistTray"),
    shortlistCount: document.getElementById("shortlistCount"),
    shortlistItems: document.getElementById("shortlistItems"),
    compareShortlistBtn: document.getElementById("compareShortlistBtn"),
    planShortlistBtn: document.getElementById("planShortlistBtn"),
    clearShortlistBtn: document.getElementById("clearShortlistBtn"),
  };

  // --- Safe sessionStorage helpers ---
  function readSession(key, fallback) {
    try {
      const raw = window.sessionStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }
  function writeSession(key, val) {
    try {
      window.sessionStorage.setItem(key, JSON.stringify(val));
    } catch {
      // In-memory fallback if sessionStorage is blocked
    }
  }

  state.context = readSession(SESSION_KEY, state.context);
  state.shortlist = readSession(SHORTLIST_KEY, []);

  // --- Scroll collapse (rAF-throttled) & IntersectionObserver ---
  let scrollTicking = false;
  window.addEventListener("scroll", () => {
    if (!scrollTicking) {
      scrollTicking = true;
      window.requestAnimationFrame(() => {
        el.hero.classList.toggle("compact", window.scrollY > 90);
        scrollTicking = false;
      });
    }
  }, { passive: true });

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const observer = !reducedMotion && "IntersectionObserver" in window
    ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("visible");
            observer.unobserve(entry.target);
          }
        });
      }, { threshold: 0.1 })
    : null;

  function observeCard(node) {
    if (observer) {
      observer.observe(node);
    } else {
      node.classList.add("visible");
    }
  }

  // --- Theme toggle ---
  el.themeBtn.addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    el.themeBtn.textContent = next === "dark" ? "Light" : "Dark";
  });

  // --- Mood-reactive background ---
  function applyMoodTheme(resp) {
    const chips = (resp.vibe_chips || []).map((c) => String(c.value || c.label).toLowerCase());
    const firstMood = (resp.picks && resp.picks[0] && resp.picks[0].matched_signals && resp.picks[0].matched_signals.mood) || [];
    const joined = [...chips, ...firstMood].join(" ").toLowerCase();
    let mood = "default";
    if (joined.includes("chilling") || joined.includes("tense")) mood = "chilling";
    else if (joined.includes("dark")) mood = "dark";
    else if (joined.includes("epic")) mood = "epic";
    else if (joined.includes("romantic")) mood = "romantic";
    else if (joined.includes("light") || joined.includes("feel good") || joined.includes("funny")) mood = "light";
    document.documentElement.setAttribute("data-mood", mood);
  }

  // --- Safe DOM element builder (textContent only) ---
  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function renderPickCard(p) {
    const card = node("article", "ticket-card");

    const posterBox = node("div", "poster-box");
    if (p.poster_url) {
      const img = document.createElement("img");
      img.src = String(p.poster_url).replace("/t/p/original/", "/t/p/w342/");
      img.alt = `${p.title} poster`;
      img.loading = "lazy";
      img.decoding = "async";
      img.width = 86;
      img.height = 128;
      img.addEventListener("error", () => {
        img.remove();
        posterBox.appendChild(node("span", "badge", p.type));
      });
      posterBox.appendChild(img);
    } else {
      posterBox.appendChild(node("span", "badge", p.type));
    }
    card.appendChild(posterBox);

    const body = node("div", "card-body");
    body.appendChild(node("h3", "card-title", `${p.title} (${p.release_year})`));

    const runtimeStr = p.type === "Series"
      ? (p.seasons ? `${p.seasons} seasons` : "Series")
      : (p.runtime_min ? `${p.runtime_min} min` : "Movie");
    const ratingStr = p.rating !== null && p.rating !== undefined ? `${p.rating}/10` : "not rated";
    const certStr = p.certificate_note ? `${p.certification_in} (${p.certificate_note})` : p.certification_in;
    body.appendChild(node("div", "meta-row", `${p.type} · ${p.language} · ${runtimeStr} · ★ ${ratingStr} · ${certStr}`));

    if (p.hook) body.appendChild(node("p", "hook-text", p.hook));
    if (p.why_matches) body.appendChild(node("p", "why-text", p.why_matches));

    const badges = node("div", "badges");
    (p.where_to_watch || []).slice(0, 4).forEach((w) => {
      badges.appendChild(node("span", "badge", `${w.platform_group} · ${w.access_type} · checked ${w.as_of}`));
    });
    body.appendChild(badges);

    const actions = node("div", "card-actions");
    if (p.tmdb_url) {
      const a = node("a", null, "TMDB");
      a.href = p.tmdb_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      actions.appendChild(a);
    }
    const saveBtn = node("button", "chip", isShortlisted(p.title_id) ? "Saved" : "+ Tonight's list");
    saveBtn.type = "button";
    saveBtn.addEventListener("click", () => toggleShortlist(p, saveBtn));
    actions.appendChild(saveBtn);

    body.appendChild(actions);
    card.appendChild(body);
    observeCard(card);
    return card;
  }

  // --- Shortlist ("Tonight's list" in sessionStorage) ---
  function isShortlisted(tid) {
    return state.shortlist.some((x) => x.title_id === tid);
  }
  function toggleShortlist(pick, btn) {
    if (isShortlisted(pick.title_id)) {
      state.shortlist = state.shortlist.filter((x) => x.title_id !== pick.title_id);
      btn.textContent = "+ Tonight's list";
    } else {
      state.shortlist.push(pick);
      btn.textContent = "Saved";
    }
    writeSession(SHORTLIST_KEY, state.shortlist);
    renderShortlist();
  }
  function renderShortlist() {
    el.shortlistCount.textContent = String(state.shortlist.length);
    el.shortlistTray.classList.toggle("hidden", state.shortlist.length === 0);
    el.shortlistItems.replaceChildren();
    state.shortlist.forEach((p) => {
      el.shortlistItems.appendChild(node("span", "badge", `${p.title} (${p.release_year})`));
    });
  }
  el.compareShortlistBtn.addEventListener("click", () => {
    if (state.shortlist.length >= 2) {
      state.context.last_picks = state.shortlist.slice(0, 3);
      sendChat("compare first and second");
    }
  });
  el.planShortlistBtn.addEventListener("click", () => sendChat("plan my night"));
  el.clearShortlistBtn.addEventListener("click", () => {
    state.shortlist = [];
    writeSession(SHORTLIST_KEY, []);
    renderShortlist();
  });

  // --- Render all 6 layouts ---
  function renderTrace(meta) {
    el.statusStrip.classList.remove("hidden");
    const ms = meta.timings_ms || {};
    const toolMs = ms.tool_ms !== undefined ? `${ms.tool_ms}ms` : "local";
    const totalMs = ms.total_ms !== undefined ? `${ms.total_ms}ms` : "-";
    el.traceSteps.textContent = `Understood → Searched (${meta.tool_used || "search_titles"}, ${toolMs}) → Picked (${meta.llm_calls || 0} LLM calls) → Checked (${totalMs})`;
    el.modeBadge.classList.toggle("hidden", meta.source !== "fallback");
  }

  function renderVibeBoard(chips) {
    el.vibeBoard.replaceChildren();
    if (!chips || chips.length === 0) {
      el.vibeBoard.classList.add("hidden");
      return;
    }
    el.vibeBoard.classList.remove("hidden");
    chips.forEach((c) => {
      const btn = node("button", "chip", `${c.label} ✕`);
      btn.type = "button";
      btn.setAttribute("aria-label", `Remove filter ${c.label}`);
      btn.addEventListener("click", () => {
        const nextFilters = { ...(state.context.last_filters || {}) };
        delete nextFilters[c.key];
        state.context.last_filters = nextFilters;
        sendChat(state.context.last_query || "recommend a movie");
      });
      el.vibeBoard.appendChild(btn);
    });
  }

  function renderResponse(resp) {
    applyMoodTheme(resp);
    renderTrace(resp.metadata || {});
    renderVibeBoard(resp.vibe_chips || []);
    el.resultsStage.replaceChildren();

    if (resp.layout === "CompareView" && (resp.comparison || []).length) {
      const wrap = node("div", "compare-table-wrap");
      const table = node("table", "compare-table");
      const head = document.createElement("tr");
      ["Title", "Type", "Year", "Language", "Runtime", "Rating", "Platforms"].forEach((h) => {
        head.appendChild(node("th", null, h));
      });
      table.appendChild(head);
      resp.comparison.forEach((p) => {
        const tr = document.createElement("tr");
        const plats = (p.where_to_watch || []).slice(0, 2).map((w) => w.platform_group).join(", ");
        [p.title, p.type, p.release_year, p.language, p.runtime_min ? `${p.runtime_min}m` : "-", p.rating_label, plats].forEach((val) => {
          tr.appendChild(node("td", null, val));
        });
        table.appendChild(tr);
      });
      wrap.appendChild(table);
      el.resultsStage.appendChild(wrap);
    } else if (resp.layout === "MovieNightPlan" && resp.plan) {
      const tl = node("div", "timeline");
      if (resp.plan.note) tl.appendChild(node("p", "meta-row", resp.plan.note));
      if (resp.plan.main) {
        tl.appendChild(node("div", "eyebrow", `Main Feature (${resp.plan.main.runtime_min || "?"} min)`));
        tl.appendChild(renderPickCard(resp.plan.main));
      }
      if (resp.plan.backup) {
        tl.appendChild(node("div", "eyebrow", `Short Backup (${resp.plan.backup.runtime_min || "?"} min)`));
        tl.appendChild(renderPickCard(resp.plan.backup));
      }
      el.resultsStage.appendChild(tl);
    } else if (resp.layout === "PlatformShelf" && resp.platform_groups) {
      Object.entries(resp.platform_groups).forEach(([plat, list]) => {
        el.resultsStage.appendChild(node("h2", null, plat));
        const row = node("div", "shelf-row");
        list.forEach((p) => row.appendChild(renderPickCard(p)));
        el.resultsStage.appendChild(row);
      });
    } else if (resp.layout === "RelaxSuggestions") {
      const box = node("div", "message-card");
      box.appendChild(node("p", null, "No exact matches for all filters. Tap one to loosen:"));
      const wrap = node("div", "follow-ups");
      (resp.relax_suggestions || []).forEach((r) => {
        const b = node("button", "chip", `Loosen ${r.relaxed_filter} (${r.matching_count} matches)`);
        b.type = "button";
        b.addEventListener("click", () => {
          const nextF = { ...(state.context.last_filters || {}) };
          delete nextF[r.relaxed_filter];
          state.context.last_filters = nextF;
          sendChat(state.context.last_query || "recommend a movie");
        });
        wrap.appendChild(b);
      });
      box.appendChild(wrap);
      el.resultsStage.appendChild(box);
    } else if (resp.layout === "Message" || resp.notice) {
      const box = node("div", "message-card");
      box.appendChild(node("p", null, resp.notice || "Try another movie or series request."));
      el.resultsStage.appendChild(box);
    }

    if ((resp.picks || []).length && resp.layout === "PickCards") {
      const grid = node("div", "cards-grid");
      el.resultsStage.appendChild(grid);
      resp.picks.forEach((p, idx) => {
        setTimeout(() => grid.appendChild(renderPickCard(p)), reducedMotion ? 0 : idx * 45);
      });
    }

    el.followUps.replaceChildren();
    if ((resp.follow_up_chips || []).length) {
      el.followUps.classList.remove("hidden");
      resp.follow_up_chips.forEach((ch) => {
        const b = node("button", "chip", ch);
        b.type = "button";
        b.addEventListener("click", () => sendChat(ch));
        el.followUps.appendChild(b);
      });
    } else {
      el.followUps.classList.add("hidden");
    }

    if (resp.updated_context) {
      state.context = resp.updated_context;
      writeSession(SESSION_KEY, state.context);
    }
    if (resp.spoken_summary) speakText(resp.spoken_summary);
  }

  function showSkeletons() {
    el.resultsStage.replaceChildren();
    const grid = node("div", "cards-grid");
    for (let i = 0; i < 2; i += 1) grid.appendChild(node("div", "skeleton"));
    el.resultsStage.appendChild(grid);
  }

  async function sendChat(message) {
    const trimmed = String(message || "").trim();
    if (!trimmed) return;
    stopSpeaking();
    if (state.abortCtrl) state.abortCtrl.abort();
    state.abortCtrl = new AbortController();

    showSkeletons();
    try {
      const res = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: trimmed, context: state.context }),
        signal: state.abortCtrl.signal,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      renderResponse(data);
    } catch (err) {
      if (err.name === "AbortError") return;
      const box = node("div", "message-card");
      box.appendChild(node("p", null, "Connection hiccup—please try again."));
      const retry = node("button", "chip", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => sendChat(trimmed));
      box.appendChild(retry);
      el.resultsStage.replaceChildren(box);
    }
  }

  el.form.addEventListener("submit", (e) => {
    e.preventDefault();
    sendChat(el.input.value);
  });

  document.querySelectorAll(".example-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = btn.getAttribute("data-prompt") || btn.textContent;
      el.input.value = p;
      sendChat(p);
    });
  });

  // --- Browser Web Speech API (client-side only) ---
  function stopSpeaking() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    el.stopSpeakBtn.classList.add("hidden");
  }

  function speakText(text) {
    if (state.muted || !("speechSynthesis" in window) || !text) return;
    stopSpeaking();
    const utt = new SpeechSynthesisUtterance(text);
    utt.lang = el.langSelect.value || "en-IN";
    utt.rate = parseFloat(el.speedSelect.value || "1");
    el.stopSpeakBtn.classList.remove("hidden");
    utt.onend = () => {
      el.stopSpeakBtn.classList.add("hidden");
      if (state.handsFree && recognition) {
        setTimeout(() => startListening(), 300);
      }
    };
    window.speechSynthesis.speak(utt);
  }

  el.muteBtn.addEventListener("click", () => {
    state.muted = !state.muted;
    el.muteBtn.setAttribute("aria-pressed", String(state.muted));
    el.muteBtn.textContent = state.muted ? "Unmute" : "Mute";
    if (state.muted) stopSpeaking();
  });
  el.stopSpeakBtn.addEventListener("click", stopSpeaking);
  el.handsFreeBtn.addEventListener("click", () => {
    state.handsFree = !state.handsFree;
    el.handsFreeBtn.setAttribute("aria-pressed", String(state.handsFree));
  });

  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;

  function startListening() {
    if (!recognition || state.listening) return;
    stopSpeaking();
    recognition.lang = el.langSelect.value || "en-IN";
    try {
      recognition.start();
    } catch {
      // Ignore already-started state
    }
  }

  if (!SpeechRec) {
    el.micBtn.classList.add("hidden");
    el.voiceNotice.textContent = "Voice input is not supported in this browser; text chat works everywhere.";
    el.voiceNotice.classList.remove("hidden");
  } else {
    recognition = new SpeechRec();
    recognition.interimResults = true;
    recognition.continuous = false;

    recognition.onstart = () => {
      state.listening = true;
      el.micBtn.classList.add("listening");
      el.micBtn.setAttribute("aria-pressed", "true");
      el.orbLabel.textContent = "Listening...";
    };
    recognition.onresult = (evt) => {
      const transcript = Array.from(evt.results).map((r) => r[0].transcript).join(" ").trim();
      el.input.value = transcript;
      if (evt.results[evt.results.length - 1].isFinal && transcript) {
        if (transcript.toLowerCase() === "stop") {
          state.handsFree = false;
          el.handsFreeBtn.setAttribute("aria-pressed", "false");
          return;
        }
        sendChat(transcript);
      }
    };
    recognition.onerror = () => {
      state.listening = false;
      el.micBtn.classList.remove("listening");
      el.orbLabel.textContent = "Tap to Speak";
    };
    recognition.onend = () => {
      state.listening = false;
      el.micBtn.classList.remove("listening");
      el.micBtn.setAttribute("aria-pressed", "false");
      el.orbLabel.textContent = "Tap to Speak";
    };

    el.micBtn.addEventListener("click", () => {
      if (state.listening) recognition.stop();
      else startListening();
    });
  }

  renderShortlist();
})();
