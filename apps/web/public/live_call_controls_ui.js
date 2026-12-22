/* Universal Live Call Controls, Transfer/3-Way Merge, Fast-Forward Skip,
 * Signal Bars & Offline Voice Cloning / Side-by-Side Audition UI.
 * Compact icon-first RTL control bar wired cleanly across all 5 systems.
 */
(function () {
  if (window.__LIVE_CALL_CONTROLS_UI__) return;
  window.__LIVE_CALL_CONTROLS_UI__ = true;

  const IS_NIDA = window.location.port === "8000" || window.location.port === "3000";
  const CC_BASE = IS_NIDA ? "/api/v1/call-controls" : "/api/call-controls";
  const VC_BASE = IS_NIDA ? "/api/v1/voice-clone" : "/api/voice-clone";

  const SVG = {
    listen: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 18v-6a9 9 0 0 1 18 0v6"/><path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z"/></svg>',
    merge: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    skip: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="5 4 15 12 5 20 5 4"/><line x1="19" y1="5" x2="19" y2="19"/></svg>',
    mic: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>',
    play: '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>',
    close: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  };

  function signalSvg(bars) {
    const b = Math.max(0, Math.min(5, Number(bars) || 0));
    const hs = [4, 7, 10, 13, 16];
    let rects = "";
    for (let i = 0; i < 5; i++) {
      const active = i < b;
      const fill = active ? (b >= 4 ? "#10b981" : b >= 2 ? "#f59e0b" : "#ef4444") : "rgba(255,255,255,.22)";
      rects += '<rect x="' + (i * 4 + 1) + '" y="' + (18 - hs[i]) + '" width="3" height="' + hs[i] + '" rx="1" fill="' + fill + '"/>';
    }
    return '<svg width="22" height="18" viewBox="0 0 22 18">' + rects + "</svg>";
  }

  const style = document.createElement("style");
  style.textContent = [
    "#lcc-bar{position:fixed;bottom:18px;right:18px;z-index:9997;display:inline-flex;align-items:center;gap:6px;padding:7px 10px;border-radius:999px;background:#0f172a;color:#f8fafc;border:1px solid rgba(255,255,255,.12);box-shadow:0 10px 28px rgba(15,23,42,.26);font:600 12.5px/1 system-ui,-apple-system,Segoe UI,sans-serif;direction:rtl}",
    ".lcc-btn{display:inline-flex;align-items:center;gap:6px;padding:7px 11px;border:none;border-radius:999px;background:rgba(255,255,255,.08);color:#f8fafc;cursor:pointer;font:inherit;transition:background .15s,transform .12s}",
    ".lcc-btn:hover{background:rgba(255,255,255,.18);transform:translateY(-1px)}",
    ".lcc-btn.on{background:#10b981;color:#fff}",
    ".lcc-btn.warn{background:#f59e0b;color:#0f172a}",
    ".lcc-sig{display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border-radius:999px;background:rgba(255,255,255,.06);font-size:11px;color:#cbd5e1}",
    "#lcc-backdrop{position:fixed;inset:0;z-index:10000;background:rgba(15,23,42,.48);backdrop-filter:blur(3px);display:none;align-items:center;justify-content:center;padding:16px}",
    "#lcc-backdrop.open{display:flex}",
    "#lcc-modal{width:100%;max-width:600px;background:#fff;color:#0f172a;border-radius:16px;box-shadow:0 24px 60px rgba(15,23,42,.3);overflow:hidden;font-family:system-ui,-apple-system,Segoe UI,sans-serif;direction:rtl;text-align:right}",
    ".lcc-head{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid #e2e8f0;background:#f8fafc;font-weight:700;font-size:14.5px}",
    ".lcc-body{padding:16px 18px;display:flex;flex-direction:column;gap:12px;max-height:78vh;overflow-y:auto}",
    ".lcc-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}",
    ".lcc-in{width:100%;padding:9px 11px;border:1.5px solid #cbd5e1;border-radius:10px;font:13px system-ui,sans-serif;box-sizing:border-box}",
    ".lcc-act{display:inline-flex;align-items:center;gap:6px;padding:9px 14px;border:none;border-radius:10px;background:#0f172a;color:#fff;font:600 12.5px system-ui,sans-serif;cursor:pointer}",
    ".lcc-act.green{background:#059669}",
    ".lcc-act.blue{background:#2563eb}",
    ".lcc-act.soft{background:#e2e8f0;color:#0f172a}",
    ".lcc-card{padding:10px 12px;border:1px solid #e2e8f0;border-radius:12px;background:#f8fafc;display:flex;align-items:center;justify-content:space-between;gap:8px}",
    ".lcc-toast{position:fixed;bottom:72px;right:18px;z-index:10001;background:#0f172a;color:#fff;padding:9px 14px;border-radius:10px;font:600 12.5px system-ui,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.22);display:none}",
  ].join("");
  document.head.appendChild(style);

  const toastEl = document.createElement("div");
  toastEl.className = "lcc-toast";
  document.body.appendChild(toastEl);
  let toastTimer = null;
  function toast(msg) {
    toastEl.textContent = msg;
    toastEl.style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.style.display = "none"; }, 3000);
  }

  const bar = document.createElement("div");
  bar.id = "lcc-bar";
  bar.innerHTML = [
    '<span class="lcc-sig" id="lcc-sig" title="قوة تغطية الشبكة">' + signalSvg(0) + '<span id="lcc-sig-txt">--</span></span>',
    '<button class="lcc-btn" id="lcc-listen" title="استماع مباشر للمكالمة ON/OFF">' + SVG.listen + '<span>استماع</span></button>',
    '<button class="lcc-btn" id="lcc-handoff" title="تحويل أو دمج مكالمة مع المدير">' + SVG.merge + '<span>تحويل/دمج</span></button>',
    '<button class="lcc-btn warn" id="lcc-skip" title="تخطي والاتصال بالرقم التالي فوراً">' + SVG.skip + '<span>التالي</span></button>',
    '<button class="lcc-btn" id="lcc-voices" title="مكتبة الأصوات والاستنساخ الأوفلاين">' + SVG.mic + '<span>الأصوات</span></button>',
  ].join("");
  document.body.appendChild(bar);

  const backdrop = document.createElement("div");
  backdrop.id = "lcc-backdrop";
  backdrop.innerHTML = '<div id="lcc-modal"><div class="lcc-head"><span id="lcc-m-title">التحكم بالمكالمة</span><button id="lcc-m-close" style="border:none;background:transparent;cursor:pointer">' + SVG.close + '</button></div><div class="lcc-body" id="lcc-m-body"></div></div>';
  document.body.appendChild(backdrop);

  const mTitle = backdrop.querySelector("#lcc-m-title");
  const mBody = backdrop.querySelector("#lcc-m-body");
  backdrop.querySelector("#lcc-m-close").onclick = () => backdrop.classList.remove("open");
  backdrop.onclick = (e) => { if (e.target === backdrop) backdrop.classList.remove("open"); };

  let state = { settings: {}, signal: {} };

  async function api(url, opts) {
    const r = await fetch(url, opts);
    return r.json();
  }

  async function refreshStatus() {
    try {
      const d = await api(CC_BASE + "/status");
      if (d && d.ok) {
        state = d;
        const listenBtn = document.getElementById("lcc-listen");
        listenBtn.classList.toggle("on", !!d.settings.live_listen_enabled);
        const handoffBtn = document.getElementById("lcc-handoff");
        handoffBtn.classList.toggle("on", !!d.settings.human_handoff_enabled);
        const sig = d.signal || {};
        document.getElementById("lcc-sig").innerHTML = signalSvg(sig.bars) + '<span>' + (sig.operator || (sig.dbm ? sig.dbm + "dBm" : "EC25")) + "</span>";
      }
    } catch (_) {}
  }

  document.getElementById("lcc-listen").onclick = async () => {
    try {
      const r = await api(CC_BASE + "/listen-toggle", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      toast(r.live_listen_enabled ? "الاستماع المباشر: شغّال" : "الاستماع المباشر: مطفأ");
      refreshStatus();
    } catch (_) { toast("تعذر تبديل الاستماع"); }
  };

  document.getElementById("lcc-skip").onclick = async () => {
    try {
      await api(CC_BASE + "/skip-next", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: "user_fast_forward" }) });
      toast("تم تخطي المكالمة والانتقال للتالي فوراً");
      refreshStatus();
    } catch (_) { toast("تعذر التخطي"); }
  };

  document.getElementById("lcc-handoff").onclick = async () => {
    await refreshStatus();
    const s = state.settings || {};
    mTitle.textContent = "التحويل والدمج الثلاثي مع المدير + قوة الشبكة";
    mBody.innerHTML = [
      '<div class="lcc-card"><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="f-handoff" ' + (s.human_handoff_enabled ? "checked" : "") + '><span>تفعيل التحويل / الدمج مع الموظف البشري (ON/OFF)</span></label></div>',
      '<div class="lcc-card"><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="f-automerge" ' + (s.auto_merge_on_human_request ? "checked" : "") + '><span>دمج تلقائي عند طلب العميل موظف بشري</span></label></div>',
      '<div class="lcc-card"><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="f-autoskip" ' + (s.auto_skip_voicemail_ivr ? "checked" : "") + '><span>تخطي تلقائي للرد الآلي والبريد الصوتي</span></label></div>',
      '<div><div style="font-size:12px;color:#475569;margin-bottom:4px">رقم المدير / الموظف الأساسي</div><input class="lcc-in" id="f-mgr" dir="ltr" placeholder="05xxxxxxxx" value="' + (s.manager_number || "") + '"></div>',
      '<div><div style="font-size:12px;color:#475569;margin-bottom:4px">الرقم البديل (إذا لم يرد المدير)</div><input class="lcc-in" id="f-sec" dir="ltr" placeholder="05xxxxxxxx" value="' + (s.secondary_contact_number || "") + '"></div>',
      '<div class="lcc-row"><button class="lcc-act" id="b-save">حفظ الإعدادات</button><button class="lcc-act blue" id="b-tr">تحويل المكالمة الآن</button><button class="lcc-act green" id="b-mg">دمج 3 أطراف (مع المدير)</button></div>',
      '<div class="lcc-card" style="background:#eff6ff;border-color:#bfdbfe"><span>تحسين تغطية EC25 وصفاء الصوت (آمن أثناء التوقف)</span><button class="lcc-act soft" id="b-opt">تحسين الإشارة الآن</button></div>',
    ].join("");
    backdrop.classList.add("open");

    const saveFn = async () => {
      await api(CC_BASE + "/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          human_handoff_enabled: document.getElementById("f-handoff").checked,
          auto_merge_on_human_request: document.getElementById("f-automerge").checked,
          auto_skip_voicemail_ivr: document.getElementById("f-autoskip").checked,
          manager_number: document.getElementById("f-mgr").value.trim(),
          secondary_contact_number: document.getElementById("f-sec").value.trim(),
        }),
      });
      toast("تم حفظ إعدادات التحويل والدمج");
      refreshStatus();
    };
    mBody.querySelector("#b-save").onclick = saveFn;
    mBody.querySelector("#b-tr").onclick = async () => {
      await saveFn();
      const r = await api(CC_BASE + "/transfer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ target_number: document.getElementById("f-mgr").value.trim() }) });
      toast(r.ok ? (r.message || "تم التحويل بنجاح") : (r.message || r.error));
    };
    mBody.querySelector("#b-mg").onclick = async () => {
      await saveFn();
      const r = await api(CC_BASE + "/merge", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ target_number: document.getElementById("f-mgr").value.trim() }) });
      toast(r.ok ? (r.message || "تم دمج المكالمة الثلاثية") : (r.message || r.error));
    };
    mBody.querySelector("#b-opt").onclick = async () => {
      const r = await api(CC_BASE + "/signal/optimize", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ force: true }) });
      toast(r.ok ? "تم تحسين تغطية الشبكة وجودة الصوت" : "المودم في مكالمة حالياً");
      refreshStatus();
    };
  };

  let activeAudio = null;
  function playUrl(url) {
    if (activeAudio) { activeAudio.pause(); activeAudio = null; }
    activeAudio = new Audio(url);
    activeAudio.play().catch(() => {});
  }

  async function openVoicesModal() {
    mTitle.textContent = "مكتبة الأصوات (مقارنة سريعة) + استنساخ صوت أوفلاين";
    mBody.innerHTML = '<div style="font-size:12.5px;color:#475569">جاري تحميل الأصوات المعتمدة...</div>';
    backdrop.classList.add("open");
    try {
      const d = await api(VC_BASE + "/voices");
      const voices = (d && d.voices) || [];
      const listHtml = voices.map((v) => {
        const badge = v.cloned ? '<span style="background:#dcfce7;color:#166534;padding:2px 7px;border-radius:999px;font-size:11px">مستنسخ أوفلاين</span>' : '<span style="background:#e2e8f0;color:#334155;padding:2px 7px;border-radius:999px;font-size:11px">' + (v.offline ? "أوفلاين" : v.provider) + "</span>";
        return '<div class="lcc-card"><div><div style="font-weight:700;font-size:13px">' + v.name + " " + badge + '</div><div style="font-size:11.5px;color:#64748b">' + v.id + " · " + v.dialect + '</div></div><button class="lcc-act soft lcc-play" data-url="' + (IS_NIDA ? "/api/v1/voice-clone/audio/" + v.id : v.audio_url) + '">' + SVG.play + " سماع</button></div>";
      }).join("");

      mBody.innerHTML = [
        '<div class="lcc-row"><span style="font-weight:700;font-size:13px">الأصوات المعتمدة (' + voices.length + ')</span><button class="lcc-act blue" id="b-compare-all">' + SVG.play + ' مقارنة سريعة متتالية</button></div>',
        '<div style="display:flex;flex-direction:column;gap:8px">' + listHtml + "</div>",
        '<hr style="border:none;border-top:1px solid #e2e8f0;margin:4px 0">',
        '<div style="font-weight:700;font-size:13.5px">استنساخ صوت جديد (أوفلاين وسريع — 6 إلى 15 ثانية WAV/MP3/M4A)</div>',
        '<input class="lcc-in" id="vc-name" placeholder="اسم الصوت (مثلاً: صوت محمد السعودي)">',
        '<div class="lcc-row"><input type="file" id="vc-file" accept=".wav,.mp3,.m4a,.ogg,.webm,audio/*"><button class="lcc-act green" id="vc-upload">استنساخ وحفظ أوفلاين</button></div>',
      ].join("");

      mBody.querySelectorAll(".lcc-play").forEach((btn) => {
        btn.onclick = () => playUrl(btn.getAttribute("data-url"));
      });
      mBody.querySelector("#b-compare-all").onclick = async () => {
        const btns = Array.from(mBody.querySelectorAll(".lcc-play"));
        for (const b of btns) {
          playUrl(b.getAttribute("data-url"));
          await new Promise((res) => setTimeout(res, 2600));
        }
      };
      mBody.querySelector("#vc-upload").onclick = async () => {
        const fileIn = mBody.querySelector("#vc-file");
        const nameIn = mBody.querySelector("#vc-name").value.trim();
        if (!fileIn.files || !fileIn.files[0]) { toast("اختر ملف صوتي أولاً"); return; }
        const fd = new FormData();
        fd.append("file", fileIn.files[0]);
        fd.append("name", nameIn || fileIn.files[0].name.replace(/\.[^.]+$/, ""));
        fd.append("dialect", "saudi");
        const r = await fetch(VC_BASE + "/upload", { method: "POST", body: fd }).then((x) => x.json());
        if (r && r.ok) {
          toast("تم استنساخ الصوت أوفلاين بنجاح!");
          openVoicesModal();
        } else {
          toast("فشل الاستنساخ: " + ((r && r.error) || "خطأ"));
        }
      };
    } catch (_) {
      mBody.innerHTML = '<div style="color:#dc2626">تعذر تحميل مكتبة الأصوات</div>';
    }
  }

  document.getElementById("lcc-voices").onclick = openVoicesModal;
  refreshStatus();
  setInterval(refreshStatus, 15000);
})();
