/* call_intelligence_ui.js v3.0 — 100% Pure AR/EN i18n + Executive Native UI + Compact Zero-Void Layout */
(function () {
  if (window.__ciAvaUiV3Loaded) return;
  window.__ciAvaUiV3Loaded = true;

  var STATE = {
    auto_hangup_enabled: true,
    graceful_farewell_drain_s: 3.5,
    dead_air_timeout_s: 30.0,
    auto_language_detect: true,
    ec25_disconnect_hygiene: true,
    instant_skip_enabled: true,
    instant_skip_voicemail: true,
    instant_skip_busy: true,
    fast_ring_timeout_s: 12.0,
    inter_call_delay_s: 0.5,
    one_ring_hangup_enabled: false,
    one_ring_duration_s: 4.5,
    hangup_on_not_interested: true,
    hangup_on_offtopic_emotional: true,
    offtopic_strike_limit: 2
  };
  var ONBOARD = null;

  var I18N = {
    en: {
      dir: "ltr",
      obTitle: "Quick Setup",
      obReadyOf: function (done, total) { return done + " of " + total + " ready"; },
      obDismiss: "Dismiss",
      stepTitles: {
        hardware: "Modem & Line",
        ai_voice: "Keys & Voice",
        kb_leads: "Business & Leads"
      },
      stepDetail: function (id, done, rawDetail) {
        var m = String(rawDetail || "").match(/\d+/);
        var num = m ? m[0] : "";
        if (id === "hardware") return done ? "Connected" : "Connect modem";
        if (id === "ai_voice") return num ? (num + " active keys") : (done ? "Active" : "Add keys");
        if (id === "kb_leads") return done ? "Ready" : "Add leads";
        return done ? "Ready" : "Pending";
      },
      cardTitle: "Call Intelligence & Dialer Speed",
      cardSub: "Automated call pacing, voicemail skip, and smart hangup rules",
      oneRingActive: "One-Ring Mode Active",
      langSwitch: "Switch to Arabic",
      tiles: {
        skip: ["Instant Skip", "Skip voicemail, busy lines, and dead rings immediately"],
        onering: ["One-Ring Hangup", "Ring once and hang up to save balance on low credit"],
        notint: ["Not-Interested Exit", "Polite farewell and immediate hangup on refusal"],
        offtopic: ["Off-Topic & Silence Guard", "End calls on irrelevant, emotional, or silent replies"],
        hangup: ["Graceful Auto-Hangup", "Finish speaking farewell cleanly before disconnecting"],
        lang: ["Auto Language & Line Check", "Match caller language and verify clean line release"]
      },
      nums: {
        ringto: "Ring timeout (s)",
        ringdur: "One-ring limit (s)",
        deadair: "Silence limit (s)",
        drain: "Farewell drain (s)"
      },
      saveBtn: "Save Settings",
      saving: "Saving...",
      saved: "Settings saved",
      saveFail: "Could not save"
    },
    ar: {
      dir: "rtl",
      obTitle: "الإعداد السريع",
      obReadyOf: function (done, total) { return done + " من " + total + " جاهز"; },
      obDismiss: "إخفاء",
      stepTitles: {
        hardware: "المودم والخط",
        ai_voice: "المفاتيح والصوت",
        kb_leads: "النشاط والأرقام"
      },
      stepDetail: function (id, done, rawDetail) {
        var m = String(rawDetail || "").match(/\d+/);
        var num = m ? m[0] : "";
        if (id === "hardware") return done ? "متصل وجاهز" : "بانتظار الربط";
        if (id === "ai_voice") return num ? (num + " مفتاح نشط") : (done ? "نشط" : "أضف المفاتيح");
        if (id === "kb_leads") return done ? "جاهز للتشغيل" : "أضف الأرقام";
        return done ? "جاهز" : "قيد الإعداد";
      },
      cardTitle: "ذكاء المكالمات وسرعة الاتصال",
      cardSub: "ضبط سرعة الاتصال والتخطي الفوري وقواعد الإنهاء الذكي",
      oneRingActive: "وضع الرنة الواحدة نشط",
      langSwitch: "التبديل للإنجليزية",
      tiles: {
        skip: ["التخطي الفوري", "تجاوز البريد الصوتي والخط المشغول فوراً"],
        onering: ["رنة واحدة وإغلاق", "رنة سريعة دون تكلفة عند انخفاض الرصيد"],
        notint: ["إنهاء عند عدم الاهتمام", "وداع لطيف وإغلاق فوري عند رفض العميل"],
        offtopic: ["تصفية الردود والصمت", "إنهاء المكالمة عند الخروج عن الموضوع أو الصمت"],
        hangup: ["إغلاق هادئ بعد الوداع", "إنهاء المكالمة تلقائياً بعد إتمام جملة الوداع"],
        lang: ["كشف اللغة وتنظيف الخط", "تبديل لغة المتصل تلقائياً والتحقق من إغلاق الخط"]
      },
      nums: {
        ringto: "مهلة الرنين (ث)",
        ringdur: "مدة الرنة (ث)",
        deadair: "مهلة الصمت (ث)",
        drain: "مهلة الوداع (ث)"
      },
      saveBtn: "حفظ الإعدادات",
      saving: "جارٍ الحفظ...",
      saved: "تم حفظ الإعدادات",
      saveFail: "تعذر الحفظ"
    }
  };

  function getLang() {
    var htmlLang = (document.documentElement.getAttribute("lang") || "").toLowerCase();
    if (htmlLang.indexOf("ar") === 0) return "ar";
    if (htmlLang.indexOf("en") === 0) return "en";
    if (document.documentElement.getAttribute("dir") === "rtl") return "ar";
    try {
      var stored = localStorage.getItem("hc_lang") || localStorage.getItem("lang") || localStorage.getItem("ci_lang") || "";
      if (stored.toLowerCase().indexOf("ar") === 0) return "ar";
      if (stored.toLowerCase().indexOf("en") === 0) return "en";
    } catch (_) {}
    return "en";
  }

  function switchLang() {
    var next = getLang() === "ar" ? "en" : "ar";
    try {
      if (typeof window.setLang === "function") {
        window.setLang(next);
      } else {
        document.documentElement.lang = next;
        document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
        try {
          if (localStorage.getItem("hc_lang") !== null || document.getElementById("klist")) {
            localStorage.setItem("hc_lang", next);
          }
          localStorage.setItem("ci_lang", next);
        } catch (_) {}
      }
    } catch (_) {
      document.documentElement.lang = next;
      document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
    }
    window.dispatchEvent(new CustomEvent("ci-lang-change", { detail: { lang: next } }));
    rerenderAll();
  }

  function isAiCallerHost() {
    return !!document.getElementById("main");
  }

  function injectStyles() {
    if (document.getElementById("ci-ava-v3-css")) return;
    var old = document.getElementById("ci-ava-v2-css");
    if (old) old.remove();

    var accent = isAiCallerHost() ? "var(--pri, #6d28d9)" : "#6366f1";
    var accentHover = isAiCallerHost() ? "var(--pri-d, #5b21b6)" : "#4f46e5";

    var css = [
      /* === COMPACT ZERO-VOID LAYOUT (AI Caller) === */
      "#main > .grid.g2 { align-items: start !important; gap: 14px !important; }",
      "#main > .grid.g2 > .card.secs { max-height: 700px !important; overflow-y: auto !important; scrollbar-width: thin; padding-right: 10px !important; }",
      "#main .card { padding: 14px 16px !important; }",
      "#main > .tabbar { margin-bottom: 10px !important; }",
      "#main > .grid.g2 > .grid { gap: 12px !important; }",
      "#main > .grid.g2 > .ci-col-stack { display: flex; flex-direction: column; gap: 14px; min-width: 0; }",
      "#main .card { margin-bottom: 0; }",

      /* === COMPACT ZERO-VOID LAYOUT (Hark Call #keys) === */
      "#klist .kt-wrap, .ktable .kt-wrap { max-height: 290px !important; overflow-y: auto !important; border-radius: 10px; scrollbar-width: thin; }",
      "#klist table thead th, .ktable table thead th { position: sticky !important; top: 0 !important; z-index: 3 !important; background: var(--card, #ffffff) !important; color: inherit !important; box-shadow: 0 1px 0 #e5e7eb; }",
      ".ci-hc-grid2 { display: grid !important; grid-template-columns: repeat(2, minmax(0, 1fr)) !important; gap: 14px !important; align-items: start !important; margin-bottom: 14px !important; }",
      "@media (max-width: 980px) { .ci-hc-grid2 { grid-template-columns: 1fr !important; } }",
      ".ci-hc-grid2 > * { margin: 0 !important; min-width: 0 !important; }",

      /* === SLEEK EXECUTIVE ONBOARDING STRIP === */
      ".ci-ob-strip { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; padding: 11px 16px; margin: 0 0 14px 0; border-radius: 14px; border: 1px solid var(--bd, #e5e7eb); background: var(--card, #ffffff); box-shadow: 0 1px 2px rgba(15,23,42,0.03); font-size: 13px; color: var(--ink, #111827); }",
      ".ci-ob-left { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }",
      ".ci-ob-title { font-weight: 700; font-size: 13px; color: var(--ink, #111827); }",
      ".ci-ob-progress { font-size: 12px; font-weight: 500; color: var(--mut, #6b7280); }",
      ".ci-ob-steps { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; flex: 1 1 auto; justify-content: center; }",
      ".ci-ob-step { display: inline-flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--ink, #111827); }",
      ".ci-ob-num { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700; background: #f3f4f6; color: #6b7280; border: 1px solid #e5e7eb; flex-shrink: 0; }",
      ".ci-ob-step.done .ci-ob-num { background: #ecfdf5; color: #16a34a; border-color: #bbf7d0; }",
      ".ci-ob-stext { display: inline-flex; align-items: baseline; gap: 5px; }",
      ".ci-ob-stitle { font-weight: 600; color: var(--ink, #111827); }",
      ".ci-ob-sdetail { font-size: 12px; color: var(--mut, #6b7280); }",
      ".ci-ob-close { width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border: none; background: transparent; cursor: pointer; font-size: 17px; line-height: 1; color: #9ca3af; border-radius: 8px; transition: background .15s, color .15s; flex-shrink: 0; }",
      ".ci-ob-close:hover { color: var(--ink, #111827); background: #f3f4f6; }",

      /* === COHESIVE CALL INTELLIGENCE CARD === */
      ".ci-ava-card { border-radius: 16px; border: 1px solid var(--bd, #e5e7eb); background: var(--card, #ffffff); padding: 16px 18px; margin: 14px 0 0 0; box-shadow: 0 1px 3px rgba(15,23,42,0.04); color: var(--ink, #111827); }",
      ".ci-col-stack .ci-ava-card { margin-top: 0; }",
      ".ci-ava-head { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 14px; padding-bottom: 12px; border-bottom: 1px solid var(--line, #f1f5f9); }",
      ".ci-ava-title { font-weight: 700; font-size: 14.5px; color: var(--ink, #111827); margin: 0; line-height: 1.3; }",
      ".ci-ava-sub { font-size: 12px; color: var(--mut, #6b7280); margin-top: 3px; }",
      ".ci-ava-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }",
      ".ci-ava-status { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 600; color: #16a34a; background: #f0fdf4; border: 1px solid #bbf7d0; padding: 4px 10px; border-radius: 999px; }",
      ".ci-ava-status-dot { width: 6px; height: 6px; border-radius: 50%; background: #16a34a; }",
      ".ci-lang-btn { display: inline-flex; align-items: center; gap: 5px; padding: 5px 11px; border-radius: 8px; border: 1px solid var(--bd, #e5e7eb); background: var(--card, #ffffff); color: var(--mut, #4b5563); font-size: 12px; font-weight: 600; cursor: pointer; transition: border-color .15s, color .15s, background .15s; }",
      ".ci-lang-btn:hover { border-color: #cbd5e1; color: var(--ink, #111827); background: #f9fafb; }",

      /* === TOGGLE TILES WITH NATIVE PILL SWITCHES === */
      ".ci-ava-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }",
      ".ci-col-stack .ci-ava-grid, .ci-hc-grid2 .ci-ava-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }",
      "@media (max-width: 900px) { .ci-ava-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }",
      "@media (max-width: 600px) { .ci-ava-grid { grid-template-columns: 1fr !important; } }",
      ".ci-ava-tile { display: flex !important; flex-direction: row !important; align-items: center !important; justify-content: space-between !important; gap: 10px !important; padding: 10px 12px !important; border-radius: 12px; border: 1px solid var(--bd, #e5e7eb); background: #fafafa; cursor: pointer; min-width: 0 !important; width: 100% !important; box-sizing: border-box !important; transition: border-color .15s, background .15s; }",
      ".ci-ava-tile:hover { border-color: #d1d5db; background: #ffffff; }",
      ".ci-ava-tile-text { flex: 1 1 auto !important; min-width: 0 !important; }",
      ".ci-ava-tile-text b { display: block; font-size: 12.5px; font-weight: 600; color: var(--ink, #111827); line-height: 1.3; }",
      ".ci-ava-tile-text small { display: block; font-size: 11px; color: var(--mut, #6b7280); margin-top: 2px; line-height: 1.35; }",

      /* Custom native-style pill switch */
      ".ci-switch { position: relative; display: inline-block; width: 36px !important; min-width: 36px !important; height: 20px !important; flex: 0 0 36px !important; }",
      ".ci-switch input { opacity: 0 !important; width: 0 !important; height: 0 !important; position: absolute !important; margin: 0 !important; }",
      ".ci-slider { position: absolute; inset: 0; background: #d1d5db; border-radius: 999px; transition: background .18s ease; }",
      ".ci-slider:before { content: ''; position: absolute; width: 16px; height: 16px; top: 2px; left: 2px; background: #ffffff; border-radius: 50%; box-shadow: 0 1px 2px rgba(15,23,42,0.18); transition: transform .18s ease; }",
      ".ci-switch input:checked + .ci-slider { background: #16a34a; }",
      ".ci-switch input:checked + .ci-slider:before { transform: translateX(16px); }",

      /* === NUMERIC INPUT ROW === */
      ".ci-ava-nums { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line, #f1f5f9); }",
      ".ci-col-stack .ci-ava-nums, .ci-hc-grid2 .ci-ava-nums { grid-template-columns: repeat(2, minmax(0, 1fr)); }",
      ".ci-ava-num { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; font-weight: 500; color: var(--mut, #6b7280); min-width: 0; }",
      ".ci-ava-num input { width: 100% !important; height: 34px; padding: 4px 10px; border-radius: 9px; border: 1px solid var(--bd, #e5e7eb); background: #ffffff; color: var(--ink, #111827); font-size: 13px; font-weight: 600; text-align: center; box-sizing: border-box; }",
      ".ci-ava-num input:focus { outline: none; border-color: " + accent + "; }",

      /* === FOOTER === */
      ".ci-ava-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 14px; }",
      ".ci-ava-msg { font-size: 12px; color: #16a34a; font-weight: 600; min-height: 18px; }",
      ".ci-ava-btn { padding: 8px 18px; border-radius: 10px; border: none; background: " + accent + "; color: #ffffff; font-weight: 600; font-size: 13px; cursor: pointer; transition: background .15s ease; }",
      ".ci-ava-btn:hover { background: " + accentHover + "; }"
    ].join("\n");

    var st = document.createElement("style");
    st.id = "ci-ava-v3-css";
    st.textContent = css;
    document.head.appendChild(st);
  }

  function renderOnboardingHtml() {
    var lang = getLang();
    var t = I18N[lang];
    var steps = (ONBOARD && ONBOARD.steps) || [];
    var doneCount = steps.filter(function (s) { return !!s.done; }).length;
    var totalCount = steps.length || 3;

    var stepsHtml = steps.map(function (s, idx) {
      var id = s.id || ("s" + idx);
      var title = t.stepTitles[id] || s.title || "";
      var detail = t.stepDetail(id, !!s.done, s.detail);
      return (
        '<div class="ci-ob-step' + (s.done ? " done" : "") + '">' +
          '<span class="ci-ob-num">' + (s.done ? "✓" : (s.step || (idx + 1))) + "</span>" +
          '<span class="ci-ob-stext">' +
            '<span class="ci-ob-stitle">' + title + "</span>" +
            '<span class="ci-ob-sdetail">· ' + detail + "</span>" +
          "</span>" +
        "</div>"
      );
    }).join("");

    return (
      '<div class="ci-ob-left">' +
        '<span class="ci-ob-title">' + t.obTitle + "</span>" +
        '<span class="ci-ob-progress">' + t.obReadyOf(doneCount, totalCount) + "</span>" +
      "</div>" +
      '<div class="ci-ob-steps">' + stepsHtml + "</div>" +
      '<button type="button" class="ci-ob-close" title="' + t.obDismiss + '" aria-label="' + t.obDismiss + '">×</button>'
    );
  }

  function renderOnboardingStrip(container) {
    if (!container || !ONBOARD || ONBOARD.dismissed) return;
    var existing = container.querySelector(".ci-ob-strip");
    var lang = getLang();
    var t = I18N[lang];
    if (existing) {
      if (existing.getAttribute("data-ci-lang") === lang) return;
      existing.setAttribute("data-ci-lang", lang);
      existing.style.direction = t.dir;
      existing.innerHTML = renderOnboardingHtml();
      wireOnboardingDismiss(existing);
      return;
    }
    var el = document.createElement("div");
    el.className = "ci-ob-strip";
    el.setAttribute("data-ci-lang", lang);
    el.style.direction = t.dir;
    el.innerHTML = renderOnboardingHtml();
    wireOnboardingDismiss(el);

    var h1 = container.querySelector(":scope > h1, :scope > .tabbar, :scope > .topbar");
    if (h1 && h1.parentElement === container && h1.nextSibling) {
      container.insertBefore(el, h1.nextSibling);
    } else {
      container.insertBefore(el, container.firstChild);
    }
  }

  function wireOnboardingDismiss(el) {
    var btn = el.querySelector(".ci-ob-close");
    if (!btn) return;
    btn.addEventListener("click", function () {
      ONBOARD.dismissed = true;
      el.remove();
      fetch("/api/onboarding/dismiss", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dismissed: true })
      }).catch(function () {});
    });
  }

  function tileHtml(prefix, key, checked, t) {
    var pair = t.tiles[key];
    return (
      '<label class="ci-ava-tile">' +
        '<span class="ci-ava-tile-text"><b>' + pair[0] + "</b><small>" + pair[1] + "</small></span>" +
        '<span class="ci-switch"><input type="checkbox" id="' + prefix + "-" + key + '"' + (checked ? " checked" : "") + '><span class="ci-slider"></span></span>' +
      "</label>"
    );
  }

  function cardHtml(prefix) {
    var s = STATE;
    var lang = getLang();
    var t = I18N[lang];
    return (
      '<div class="ci-ava-head">' +
        "<div>" +
          '<h3 class="ci-ava-title">' + t.cardTitle + "</h3>" +
          '<div class="ci-ava-sub">' + t.cardSub + "</div>" +
        "</div>" +
        '<div class="ci-ava-actions">' +
          (s.one_ring_hangup_enabled
            ? '<span class="ci-ava-status" id="' + prefix + '-orstatus"><span class="ci-ava-status-dot"></span>' + t.oneRingActive + "</span>"
            : '<span class="ci-ava-status" id="' + prefix + '-orstatus" style="display:none;"><span class="ci-ava-status-dot"></span>' + t.oneRingActive + "</span>") +
          '<button type="button" class="ci-lang-btn" id="' + prefix + '-langbtn">' + t.langSwitch + "</button>" +
        "</div>" +
      "</div>" +
      '<div class="ci-ava-grid">' +
        tileHtml(prefix, "skip", s.instant_skip_enabled, t) +
        tileHtml(prefix, "onering", s.one_ring_hangup_enabled, t) +
        tileHtml(prefix, "notint", s.hangup_on_not_interested, t) +
        tileHtml(prefix, "offtopic", s.hangup_on_offtopic_emotional, t) +
        tileHtml(prefix, "hangup", s.auto_hangup_enabled, t) +
        tileHtml(prefix, "lang", s.auto_language_detect, t) +
      "</div>" +
      '<div class="ci-ava-nums">' +
        '<label class="ci-ava-num"><span>' + t.nums.ringto + '</span><input type="number" step="1" min="6" max="30" id="' + prefix + '-ringto" value="' + (s.fast_ring_timeout_s || 12) + '"></label>' +
        '<label class="ci-ava-num"><span>' + t.nums.ringdur + '</span><input type="number" step="0.5" min="3" max="6.5" id="' + prefix + '-ringdur" value="' + (s.one_ring_duration_s || 4.5) + '"></label>' +
        '<label class="ci-ava-num"><span>' + t.nums.deadair + '</span><input type="number" step="1" min="8" max="90" id="' + prefix + '-deadair" value="' + (s.dead_air_timeout_s || 30) + '"></label>' +
        '<label class="ci-ava-num"><span>' + t.nums.drain + '</span><input type="number" step="0.5" min="1" max="8" id="' + prefix + '-drain" value="' + (s.graceful_farewell_drain_s || 3.5) + '"></label>' +
      "</div>" +
      '<div class="ci-ava-foot">' +
        '<span class="ci-ava-msg" id="' + prefix + '-msg"></span>' +
        '<button type="button" class="ci-ava-btn" id="' + prefix + '-save">' + t.saveBtn + "</button>" +
      "</div>"
    );
  }

  function wireCard(root, prefix) {
    var lang = getLang();
    var t = I18N[lang];
    root.setAttribute("data-ci-lang", lang);
    root.style.direction = t.dir;
    root.style.textAlign = t.dir === "rtl" ? "right" : "left";

    var langBtn = root.querySelector("#" + prefix + "-langbtn");
    if (langBtn) {
      langBtn.addEventListener("click", switchLang);
    }

    var btn = root.querySelector("#" + prefix + "-save");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var curT = I18N[getLang()];
      var msgEl = root.querySelector("#" + prefix + "-msg");
      if (msgEl) msgEl.textContent = curT.saving;
      var langEc25 = !!root.querySelector("#" + prefix + "-lang").checked;
      var payload = {
        instant_skip_enabled: !!root.querySelector("#" + prefix + "-skip").checked,
        instant_skip_voicemail: !!root.querySelector("#" + prefix + "-skip").checked,
        instant_skip_busy: !!root.querySelector("#" + prefix + "-skip").checked,
        one_ring_hangup_enabled: !!root.querySelector("#" + prefix + "-onering").checked,
        hangup_on_not_interested: !!root.querySelector("#" + prefix + "-notint").checked,
        hangup_on_offtopic_emotional: !!root.querySelector("#" + prefix + "-offtopic").checked,
        auto_hangup_enabled: !!root.querySelector("#" + prefix + "-hangup").checked,
        auto_language_detect: langEc25,
        ec25_disconnect_hygiene: langEc25,
        fast_ring_timeout_s: parseFloat(root.querySelector("#" + prefix + "-ringto").value) || 12.0,
        one_ring_duration_s: parseFloat(root.querySelector("#" + prefix + "-ringdur").value) || 4.5,
        dead_air_timeout_s: parseFloat(root.querySelector("#" + prefix + "-deadair").value) || 30.0,
        graceful_farewell_drain_s: parseFloat(root.querySelector("#" + prefix + "-drain").value) || 3.5
      };
      fetch("/api/call-intelligence/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (d && d.settings) Object.assign(STATE, d.settings);
        var st = root.querySelector("#" + prefix + "-orstatus");
        if (st) st.style.display = STATE.one_ring_hangup_enabled ? "inline-flex" : "none";
        if (msgEl) {
          msgEl.textContent = curT.saved;
          setTimeout(function () { msgEl.textContent = ""; }, 2500);
        }
      }).catch(function () {
        if (msgEl) msgEl.textContent = curT.saveFail;
      });
    });
  }

  function refreshCardIfNeeded(card, prefix) {
    if (!card) return;
    var lang = getLang();
    if (card.getAttribute("data-ci-lang") !== lang) {
      card.innerHTML = cardHtml(prefix);
      wireCard(card, prefix);
    }
  }

  function compactHarkCallKeys() {
    var klist = document.getElementById("klist");
    if (!klist) return false;
    var parent = klist.parentElement;
    if (!parent) return false;

    renderOnboardingStrip(parent);

    var keysbox = parent.querySelector(".card.keysbox");
    var kstat = document.getElementById("kstat");
    if (keysbox && kstat && keysbox.parentElement === kstat.parentElement && !keysbox.parentElement.classList.contains("ci-hc-grid2")) {
      var p1 = keysbox.parentElement;
      var g1 = document.createElement("div");
      g1.className = "ci-hc-grid2";
      p1.insertBefore(g1, keysbox);
      g1.appendChild(keysbox);
      g1.appendChild(kstat);
    }

    var terms = document.getElementById("terms");
    if (terms && terms.previousElementSibling && terms.previousElementSibling.classList.contains("card") && terms.previousElementSibling.parentElement === terms.parentElement && !terms.parentElement.classList.contains("ci-hc-grid2")) {
      var prev = terms.previousElementSibling;
      var p2 = terms.parentElement;
      var g2 = document.createElement("div");
      g2.className = "ci-hc-grid2";
      p2.insertBefore(g2, prev);
      g2.appendChild(prev);
      g2.appendChild(terms);
    }

    var cc = document.getElementById("hc-customer-care-panel");
    var existingCard = document.getElementById("ci-ava-inline-card");
    if (!existingCard) {
      existingCard = document.createElement("div");
      existingCard.id = "ci-ava-inline-card";
      existingCard.className = "ci-ava-card";
      existingCard.innerHTML = cardHtml("ci-inline");
      wireCard(existingCard, "ci-inline");
    } else {
      refreshCardIfNeeded(existingCard, "ci-inline");
    }

    if (cc && cc.parentElement && !cc.parentElement.classList.contains("ci-hc-grid2")) {
      var p3 = cc.parentElement;
      var g3 = document.createElement("div");
      g3.className = "ci-hc-grid2";
      p3.insertBefore(g3, cc);
      g3.appendChild(existingCard);
      g3.appendChild(cc);
    } else if (!existingCard.parentElement) {
      parent.appendChild(existingCard);
    }
    return true;
  }

  function compactAiCaller() {
    var main = document.getElementById("main");
    if (!main) return;
    renderOnboardingStrip(main);

    var hash = (location.hash || "").toLowerCase();
    var isAgentOrSettings = hash.indexOf("agent") !== -1 || hash.indexOf("set") !== -1 || !!main.querySelector(".card.secs") || !!main.querySelector(".tabbar");
    if (!isAgentOrSettings) return;

    var existing = document.getElementById("ci-ava-inline-card");
    if (existing) {
      refreshCardIfNeeded(existing, "ci-inline");
      return;
    }

    var card = document.createElement("div");
    card.id = "ci-ava-inline-card";
    card.className = "ci-ava-card";
    card.innerHTML = cardHtml("ci-inline");
    wireCard(card, "ci-inline");

    var g2 = main.querySelector(":scope > .grid.g2");
    var leftSecs = g2 ? g2.querySelector(":scope > .card.secs") : null;
    if (g2 && leftSecs && g2.children.length >= 2) {
      var rightCol = g2.children[1];
      if (!rightCol.classList.contains("ci-col-stack")) {
        var stack = document.createElement("div");
        stack.className = "ci-col-stack";
        g2.replaceChild(stack, rightCol);
        stack.appendChild(rightCol);
        stack.appendChild(card);
      } else {
        rightCol.appendChild(card);
      }
    } else {
      main.appendChild(card);
    }
  }

  function rerenderAll() {
    document.querySelectorAll(".ci-ob-strip").forEach(function (el) {
      var lang = getLang();
      var t = I18N[lang];
      el.setAttribute("data-ci-lang", lang);
      el.style.direction = t.dir;
      el.innerHTML = renderOnboardingHtml();
      wireOnboardingDismiss(el);
    });
    var card = document.getElementById("ci-ava-inline-card");
    if (card) {
      card.innerHTML = cardHtml("ci-inline");
      wireCard(card, "ci-inline");
    }
  }

  function mountAll() {
    injectStyles();
    if (!compactHarkCallKeys()) {
      compactAiCaller();
    }
  }

  function loadAndMount() {
    Promise.all([
      fetch("/api/call-intelligence/status").then(function (r) { return r.json(); }).catch(function () { return null; }),
      fetch("/api/onboarding/status").then(function (r) { return r.json(); }).catch(function () { return null; })
    ]).then(function (res) {
      if (res[0] && res[0].settings) Object.assign(STATE, res[0].settings);
      if (res[1] && res[1].ok) ONBOARD = res[1];
      mountAll();
    });
  }

  var timer = null;
  function scheduleMount() {
    clearTimeout(timer);
    timer = setTimeout(mountAll, 160);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadAndMount);
  } else {
    loadAndMount();
  }
  window.addEventListener("hashchange", scheduleMount);
  window.addEventListener("ci-lang-change", rerenderAll);
  new MutationObserver(function () { rerenderAll(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["lang", "dir"] });
  new MutationObserver(scheduleMount).observe(document.body || document.documentElement, { childList: true, subtree: true });
})();
