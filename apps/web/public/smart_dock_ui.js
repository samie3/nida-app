/* smart_dock_ui.js v3.0 — 100% Pure AR/EN i18n + Non-Overlapping Native Placement */
(function () {
  if (window.__smartDockV3Loaded) return;
  window.__smartDockV3Loaded = true;

  var I18N = {
    en: {
      dir: "ltr",
      title: "Smart Tools",
      ready: "Ready",
      items: [
        { target: "sk-fab", label: "Smart Key Paste", sub: "Keys" },
        { target: "ab-fab", label: "Script Split Tests", sub: "Tests" },
        { target: "lcc-bar", label: "Live Call Controls", sub: "Live" },
        { target: "ec25-addons-fab", label: "Call Routing & Alerts", sub: "Routing" }
      ]
    },
    ar: {
      dir: "rtl",
      title: "الأدوات الذكية",
      ready: "جاهز",
      items: [
        { target: "sk-fab", label: "لصق المفاتيح الذكي", sub: "المفاتيح" },
        { target: "ab-fab", label: "اختبارات النصوص", sub: "التجارب" },
        { target: "lcc-bar", label: "التحكم المباشر والإشارة", sub: "مباشر" },
        { target: "ec25-addons-fab", label: "التحويل الذكي والتنبيهات", sub: "التحويل" }
      ]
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

  function injectStyles() {
    if (document.getElementById("smart-dock-v3-css")) return;
    var old = document.getElementById("smart-dock-css");
    if (old) old.remove();

    var css = document.createElement("style");
    css.id = "smart-dock-v3-css";
    css.textContent = [
      "#ab-fab, #ec25-addons-fab, #sk-fab { display: none !important; }",
      "#lcc-bar { display: none !important; bottom: 68px !important; inset-inline-end: 18px !important; z-index: 9998 !important; }",
      "#lcc-bar.sd-open { display: flex !important; }",

      /* Inline mode (inside topbar or sidebar footer — NEVER overlaps tables!) */
      "#sd-wrap { position: relative; display: inline-flex; align-items: center; z-index: 999; font-family: inherit; }",
      "#sd-wrap.sd-fixed { position: fixed; bottom: 16px; inset-inline-end: 16px; z-index: 9999; }",
      "#sd-wrap.sd-sidebar { display: block; width: calc(100% - 24px); margin: 12px 12px 16px 12px; }",
      "#sd-wrap.sd-sidebar #sd-btn { width: 100%; justify-content: space-between; }",

      "#sd-btn { display: inline-flex; align-items: center; gap: 8px; padding: 7px 13px; border-radius: 10px; border: 1px solid #e5e7eb; background: #ffffff; color: #111827; font-size: 12.5px; font-weight: 600; cursor: pointer; box-shadow: 0 1px 2px rgba(15,23,42,0.05); transition: border-color .15s ease, background .15s ease; }",
      "#sd-btn:hover { background: #f9fafb; border-color: #cbd5e1; }",
      "#sd-dot { width: 7px; height: 7px; border-radius: 50%; background: #16a34a; flex-shrink: 0; }",
      "#sd-chev { opacity: .6; font-size: 11px; }",

      "#sd-menu { position: absolute; min-width: 248px; background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px; padding: 6px; box-shadow: 0 12px 32px rgba(15,23,42,0.12); display: none; flex-direction: column; gap: 2px; z-index: 10000; }",
      "#sd-wrap.sd-drop-down #sd-menu { top: calc(100% + 6px); inset-inline-end: 0; }",
      "#sd-wrap.sd-drop-up #sd-menu { bottom: calc(100% + 8px); inset-inline-start: 0; }",
      "#sd-menu.open { display: flex; }",

      ".sd-hdr { font-size: 11.5px; font-weight: 600; color: #6b7280; padding: 6px 10px 8px; border-bottom: 1px solid #f1f5f9; margin-bottom: 3px; display: flex; justify-content: space-between; align-items: center; }",
      ".sd-ready { color: #16a34a; font-weight: 600; }",
      ".sd-item { display: flex; align-items: center; justify-content: space-between; gap: 10px; width: 100%; background: transparent; border: none; color: #111827; padding: 8px 10px; border-radius: 9px; font-size: 12.5px; font-weight: 500; cursor: pointer; transition: background .12s ease; }",
      ".sd-item:hover { background: #f3f4f6; }",
      ".sd-sub { font-size: 11px; color: #6b7280; }"
    ].join("\n");
    document.head.appendChild(css);
  }

  function renderMenuContent(wrap) {
    var lang = getLang();
    var t = I18N[lang];
    wrap.style.direction = t.dir;
    wrap.setAttribute("data-sd-lang", lang);

    var itemsHtml = t.items.map(function (it) {
      return (
        '<button type="button" class="sd-item" data-target="' + it.target + '">' +
          "<span>" + it.label + "</span>" +
          '<span class="sd-sub">' + it.sub + "</span>" +
        "</button>"
      );
    }).join("");

    wrap.innerHTML =
      '<div id="sd-menu" role="menu">' +
        '<div class="sd-hdr"><span>' + t.title + '</span><span class="sd-ready">' + t.ready + "</span></div>" +
        itemsHtml +
      "</div>" +
      '<button type="button" id="sd-btn" aria-expanded="false">' +
        '<span style="display:inline-flex;align-items:center;gap:7px;"><span id="sd-dot"></span><span>' + t.title + "</span></span>" +
        '<span id="sd-chev">▾</span>' +
      "</button>";

    var btn = wrap.querySelector("#sd-btn");
    var menu = wrap.querySelector("#sd-menu");
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = menu.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    menu.querySelectorAll(".sd-item").forEach(function (it) {
      it.addEventListener("click", function () {
        var tid = it.getAttribute("data-target");
        menu.classList.remove("open");
        btn.setAttribute("aria-expanded", "false");
        var el = document.getElementById(tid);
        if (!el) return;
        if (tid === "lcc-bar") {
          el.classList.toggle("sd-open");
        } else {
          el.click();
        }
      });
    });
  }

  function buildDock() {
    injectStyles();
    var existing = document.getElementById("sd-wrap");
    if (existing) {
      if (existing.getAttribute("data-sd-lang") !== getLang()) {
        renderMenuContent(existing);
      }
      return;
    }

    var wrap = document.createElement("div");
    wrap.id = "sd-wrap";
    renderMenuContent(wrap);

    // 1. Hark Call: mount cleanly inside the top header bar next to #langBtn (ZERO overlap with 29-key table!)
    var langBtn = document.getElementById("langBtn");
    if (langBtn && langBtn.parentElement) {
      wrap.className = "sd-drop-down";
      langBtn.parentElement.insertBefore(wrap, langBtn);
    } else {
      // 2. AI Caller: mount cleanly inside the left sidebar footer (ZERO overlap with main content!)
      var sidebar = document.querySelector("aside, .sidebar, .sb, nav.nav");
      if (sidebar) {
        wrap.className = "sd-sidebar sd-drop-up";
        sidebar.appendChild(wrap);
      } else {
        // 3. Fallback: bottom-end corner
        wrap.className = "sd-fixed sd-drop-up";
        document.body.appendChild(wrap);
      }
    }

    document.addEventListener("click", function (e) {
      var menu = wrap.querySelector("#sd-menu");
      var btn = wrap.querySelector("#sd-btn");
      if (menu && btn && !wrap.contains(e.target)) {
        menu.classList.remove("open");
        btn.setAttribute("aria-expanded", "false");
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", buildDock);
  } else {
    buildDock();
  }
  window.addEventListener("ci-lang-change", buildDock);
  new MutationObserver(buildDock).observe(document.documentElement, { attributes: true, attributeFilter: ["lang", "dir"] });
})();
