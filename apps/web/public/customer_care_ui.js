/* customer_care_ui.js v3.0 — 100% Pure AR/EN i18n + Clean Aligned Executive Card */
(function () {
  if (window.__hcCareV3Mounted) return;
  window.__hcCareV3Mounted = true;

  var PANEL_ID = "hc-customer-care-panel";
  var STYLE_ID = "hc-customer-care-v3-css";
  var LAST_DATA = null;

  var I18N = {
    en: {
      dir: "ltr",
      title: "Customer Care & Automated Follow-Up",
      sub: "Live calendar availability, meeting links, appointment reminders, follow-ups, and quote delivery",
      saveBtn: "Save Settings",
      saving: "Saving...",
      saved: "Settings saved",
      loadErr: "Could not load customer care settings",
      noProducts: "Quotes use your products and prices. Add them first.",
      noProductsCta: "Add products & services",
      saveErr: "Could not save settings",
      toggles: {
        calCheck: "Check live calendar availability before booking",
        meet: "Generate meeting link automatically",
        rem15: "Send reminder before appointment",
        remUnit: "min",
        followup: "Gentle follow-up reminder",
        sheets: "Sync leads to spreadsheet automatically",
        contacts: "Sync leads to contacts automatically",
        appscript: "Enable automated data webhook",
        quote: "Send company profile & price quote",
        saudiNorm: "Normalize Saudi Riyal pronunciation"
      },
      days3: "Every 3 days",
      days5: "Every 5 days",
      approveFirst: "Approve first",
      autoSend: "Auto send",
      fields: {
        calProv: "Calendar Provider",
        provGoogle: "Google Calendar",
        provCalcom: "Open Calendar",
        provBoth: "Both Providers",
        calcomUrl: "Booking Service Link",
        calcomUrlPh: "Enter booking service link",
        calcomKey: "Booking Access Key",
        calcomKeyPh: "Enter access key",
        calcomEvt: "Event Type Identifier",
        calcomEvtPh: "Enter event identifier",
        sheetId: "Spreadsheet Identifier",
        sheetIdPh: "Enter spreadsheet identifier",
        hookUrl: "Automation Endpoint Link",
        hookUrlPh: "Enter automation link",
        profPdf: "Company Profile File Path",
        profPdfPh: "Enter local profile file path"
      }
    },
    ar: {
      dir: "rtl",
      title: "أتمتة خدمة العملاء وإدارة المتابعة",
      sub: "فحص التوفر الحقيقي، روابط الاجتماعات، تذكيرات المواعيد، المتابعات اللطيفة، وإرسال عروض الأسعار",
      saveBtn: "حفظ الإعدادات",
      saving: "قاعد نحفظ...",
      saved: "تم حفظ الإعدادات",
      loadErr: "تعذر تحميل إعدادات خدمة العملاء",
      noProducts: "عروض الأسعار تطلع من منتجاتك وأسعارك. أضفها أول.",
      noProductsCta: "أضف المنتجات والخدمات",
      saveErr: "تعذر حفظ الإعدادات",
      toggles: {
        calCheck: "فحص التوفر الحقيقي في التقويم قبل الحجز",
        meet: "إنشاء رابط الاجتماع بشكل تلقائي عند التأكيد",
        rem15: "تذكير العميل قبل الموعد بـ",
        remUnit: "دقيقة",
        followup: "متابعة لطيفة تلقائية",
        sheets: "مزامنة العملاء مع جدول البيانات بشكل تلقائي",
        contacts: "حفظ العملاء في جهات الاتصال بشكل تلقائي",
        appscript: "تفعيل الربط التلقائي للبيانات",
        quote: "إرسال الملف التعريفي وعرض السعر",
        saudiNorm: "تطبيع النطق السعودي للريال"
      },
      days3: "كل 3 أيام",
      days5: "كل 5 أيام",
      approveFirst: "بعد موافقتك",
      autoSend: "إرسال تلقائي",
      fields: {
        calProv: "مزود التقويم",
        provGoogle: "تقويم جوجل",
        provCalcom: "التقويم المفتوح",
        provBoth: "المزودين الاثنين مع بعض",
        calcomUrl: "رابط خدمة المواعيد",
        calcomUrlPh: "أدخل رابط خدمة المواعيد",
        calcomKey: "مفتاح ربط المواعيد",
        calcomKeyPh: "أدخل مفتاح الربط",
        calcomEvt: "معرّف نوع الموعد",
        calcomEvtPh: "أدخل معرّف الموعد",
        sheetId: "معرّف جدول البيانات",
        sheetIdPh: "أدخل معرّف الجدول",
        hookUrl: "رابط الربط التلقائي",
        hookUrlPh: "أدخل رابط الربط التلقائي",
        profPdf: "مسار الملف التعريفي للشركة",
        profPdfPh: "أدخل مسار الملف التعريفي على الجهاز"
      }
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
    } catch {}
    return "ar";
  }

  function injectStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var css = [
      "#hc-customer-care-panel { background: var(--card, #ffffff); border: 1px solid var(--bd, #e5e7eb); border-radius: 16px; padding: 16px 18px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); color: var(--ink, #111827); }",
      "#hc-customer-care-panel .cc-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; padding-bottom: 12px; border-bottom: 1px solid var(--line, #f1f5f9); }",
      "#hc-customer-care-panel .cc-title { margin: 0; font-size: 14.5px; font-weight: 700; color: var(--ink, #111827); line-height: 1.3; }",
      "#hc-customer-care-panel .cc-sub { font-size: 12px; color: var(--mut, #6b7280); margin-top: 3px; line-height: 1.4; }",
      "#hc-customer-care-panel .cc-save { padding: 8px 16px; border-radius: 10px; border: none; background: #6366f1; color: #ffffff; font-weight: 600; font-size: 12.5px; cursor: pointer; flex-shrink: 0; transition: background .15s; }",
      "#hc-customer-care-panel .cc-save:hover { background: #4f46e5; }",
      "#hc-customer-care-panel .cc-status { font-size: 12px; color: #16a34a; font-weight: 600; margin-bottom: 8px; min-height: 0; }",

      "#hc-customer-care-panel .cc-toggles { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }",
      "@media (max-width: 760px) { #hc-customer-care-panel .cc-toggles { grid-template-columns: 1fr; } }",
      "#hc-customer-care-panel .cc-row { display: flex; flex-direction: column; gap: 7px; padding: 10px 12px; border-radius: 11px; border: 1px solid var(--bd, #e5e7eb); background: #fafafa; min-width: 0; }",
      "#hc-customer-care-panel .cc-row-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; cursor: pointer; font-size: 12.5px; font-weight: 500; color: var(--ink, #111827); line-height: 1.35; }",
      "#hc-customer-care-panel .cc-row-top span.cc-lbl { flex: 1 1 auto; min-width: 0; }",
      "#hc-customer-care-panel .cc-row-sub { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding-top: 4px; }",
      "#hc-customer-care-panel .cc-row-sub select, #hc-customer-care-panel .cc-row-sub input[type=number] { width: auto !important; min-width: 70px; height: 30px; padding: 3px 8px !important; border-radius: 8px; border: 1px solid #d1d5db; background: #ffffff; color: #111827; font-size: 12px !important; }",
      "#hc-customer-care-panel .cc-unit { font-size: 12px; color: #6b7280; }",

      /* Pill switch overriding Hark Call's global input { width: 100% } */
      "#hc-customer-care-panel .cc-sw { position: relative; display: inline-block; width: 34px !important; min-width: 34px !important; height: 19px !important; flex: 0 0 34px !important; }",
      "#hc-customer-care-panel .cc-sw input { opacity: 0 !important; width: 0 !important; height: 0 !important; position: absolute !important; margin: 0 !important; }",
      "#hc-customer-care-panel .cc-sl { position: absolute; inset: 0; background: #d1d5db; border-radius: 999px; transition: background .18s; }",
      "#hc-customer-care-panel .cc-sl:before { content: ''; position: absolute; width: 15px; height: 15px; top: 2px; left: 2px; background: #ffffff; border-radius: 50%; box-shadow: 0 1px 2px rgba(15,23,42,0.18); transition: transform .18s; }",
      "#hc-customer-care-panel .cc-sw input:checked + .cc-sl { background: #16a34a; }",
      "#hc-customer-care-panel .cc-sw input:checked + .cc-sl:before { transform: translateX(15px); }",

      "#hc-customer-care-panel .cc-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--line, #f1f5f9); }",
      "@media (max-width: 760px) { #hc-customer-care-panel .cc-fields { grid-template-columns: 1fr; } }",
      "#hc-customer-care-panel .cc-field { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; font-weight: 600; color: var(--mut, #4b5563); min-width: 0; }",
      "#hc-customer-care-panel .cc-field.cc-span2 { grid-column: 1 / -1; }",
      "#hc-customer-care-panel .cc-field input, #hc-customer-care-panel .cc-field select { width: 100% !important; height: 34px; padding: 5px 10px !important; border-radius: 9px; border: 1px solid var(--bd, #e5e7eb); background: #ffffff; color: var(--ink, #111827); font-size: 12.5px !important; box-sizing: border-box; }"
    ].join("\n");
    var st = document.createElement("style");
    st.id = STYLE_ID;
    st.textContent = css;
    document.head.appendChild(st);
  }

  async function loadCare() {
    var r = await fetch("/api/customer-care/settings");
    if (!r.ok) throw new Error("Failed to load");
    return await r.json();
  }

  async function saveCare(patch) {
    var r = await fetch("/api/customer-care/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch)
    });
    if (!r.ok) throw new Error("Failed to save");
    return await r.json();
  }

  function swRow(id, label, subHtml) {
    return (
      '<div class="cc-row">' +
        '<label class="cc-row-top">' +
          '<span class="cc-lbl">' + label + "</span>" +
          '<span class="cc-sw"><input type="checkbox" id="' + id + '"><span class="cc-sl"></span></span>' +
        "</label>" +
        (subHtml ? '<div class="cc-row-sub">' + subHtml + "</div>" : "") +
      "</div>"
    );
  }

  function renderPanelContent(wrap) {
    var lang = getLang();
    var t = I18N[lang];
    wrap.setAttribute("data-cc-lang", lang);
    wrap.style.direction = t.dir;
    wrap.style.textAlign = t.dir === "rtl" ? "right" : "left";

    wrap.innerHTML = [
      '<div class="cc-head">',
      '  <div><h3 class="cc-title">' + t.title + "</h3>",
      '  <div class="cc-sub">' + t.sub + "</div></div>",
      '  <button type="button" id="cc_save_btn" class="cc-save">' + t.saveBtn + "</button>",
      "</div>",
      '<div id="cc_status" class="cc-status"></div>',
      '<div id="cc_empty" class="cc-status" hidden></div>',
      '<div class="cc-toggles">',
      swRow("cc_cal_check", t.toggles.calCheck, ""),
      swRow("cc_meet", t.toggles.meet, ""),
      swRow("cc_rem15", t.toggles.rem15, '<input type="number" id="cc_rem_min" min="5" max="120" value="15"><span class="cc-unit">' + t.toggles.remUnit + "</span>"),
      swRow("cc_followup", t.toggles.followup,
        '<select id="cc_fu_days"><option value="3">' + t.days3 + '</option><option value="5">' + t.days5 + "</option></select>" +
        '<select id="cc_fu_mode"><option value="approve_first">' + t.approveFirst + '</option><option value="auto_send">' + t.autoSend + "</option></select>"
      ),
      swRow("cc_sheets", t.toggles.sheets, ""),
      swRow("cc_contacts", t.toggles.contacts, ""),
      swRow("cc_appscript", t.toggles.appscript, ""),
      swRow("cc_quote", t.toggles.quote,
        '<select id="cc_q_mode"><option value="approve_first">' + t.approveFirst + '</option><option value="auto_send">' + t.autoSend + "</option></select>"
      ),
      swRow("cc_saudi_norm", t.toggles.saudiNorm, ""),
      "</div>",
      '<div class="cc-fields">',
      '  <label class="cc-field">' + t.fields.calProv + '<select id="cc_cal_prov"><option value="google">' + t.fields.provGoogle + '</option><option value="calcom">' + t.fields.provCalcom + '</option><option value="both">' + t.fields.provBoth + "</option></select></label>",
      '  <label class="cc-field">' + t.fields.calcomUrl + '<input type="text" id="cc_calcom_url" placeholder="' + t.fields.calcomUrlPh + '"></label>',
      '  <label class="cc-field">' + t.fields.calcomKey + '<input type="password" id="cc_calcom_key" placeholder="' + t.fields.calcomKeyPh + '"></label>',
      '  <label class="cc-field">' + t.fields.calcomEvt + '<input type="text" id="cc_calcom_evt" placeholder="' + t.fields.calcomEvtPh + '"></label>',
      '  <label class="cc-field">' + t.fields.sheetId + '<input type="text" id="cc_sheet_id" placeholder="' + t.fields.sheetIdPh + '"></label>',
      '  <label class="cc-field">' + t.fields.hookUrl + '<input type="text" id="cc_hook_url" placeholder="' + t.fields.hookUrlPh + '"></label>',
      '  <label class="cc-field cc-span2">' + t.fields.profPdf + '<input type="text" id="cc_prof_pdf" placeholder="' + t.fields.profPdfPh + '"></label>',
      "</div>"
    ].join("");

    if (LAST_DATA) hydrate(wrap, LAST_DATA);

    var saveBtn = wrap.querySelector("#cc_save_btn");
    var st = wrap.querySelector("#cc_status");
    if (saveBtn) {
      saveBtn.addEventListener("click", async function () {
        var curT = I18N[getLang()];
        st.textContent = curT.saving;
        try {
          var saved = await saveCare(collect(wrap));
          LAST_DATA = saved;
          hydrate(wrap, saved);
          st.textContent = curT.saved;
          setTimeout(function () { st.textContent = ""; }, 2500);
        } catch {
          st.textContent = curT.saveErr;
        }
      });
    }
  }

  function hydrate(el, d) {
    if (!d) return;
    var empty = el.querySelector("#cc_empty");
    if (empty) {
      var tt = I18N[getLang()];
      var pfx = /^\/(ar|en)(\/|$)/.test(location.pathname) ? location.pathname.slice(0, 3) : "/" + getLang();
      empty.hidden = d.has_products !== false;
      empty.innerHTML = d.has_products === false
        ? tt.noProducts + ' <a href="' + pfx + (d.setup_href || "/workspace?tab=products") + '">' + tt.noProductsCta + "</a>"
        : "";
    }
    el.querySelector("#cc_cal_check").checked = !!d.calendar_real_availability_check;
    el.querySelector("#cc_meet").checked = !!d.auto_google_meet_link;
    el.querySelector("#cc_rem15").checked = !!d.appointment_reminder_15m;
    el.querySelector("#cc_rem_min").value = d.appointment_reminder_minutes || 15;
    el.querySelector("#cc_followup").checked = !!d.gentle_followup_reminders;
    el.querySelector("#cc_fu_days").value = String(d.followup_interval_days || 3);
    el.querySelector("#cc_fu_mode").value = d.followup_send_mode || "approve_first";
    el.querySelector("#cc_sheets").checked = !!d.google_sheets_sync;
    el.querySelector("#cc_contacts").checked = !!d.google_contacts_sync;
    el.querySelector("#cc_appscript").checked = !!d.apps_script_webhook;
    el.querySelector("#cc_quote").checked = !!d.auto_send_profile_and_quote;
    el.querySelector("#cc_q_mode").value = d.quote_send_mode || "approve_first";
    el.querySelector("#cc_saudi_norm").checked = d.saudi_pronunciation_norm !== false;
    el.querySelector("#cc_cal_prov").value = d.calendar_provider || "google";
    el.querySelector("#cc_calcom_url").value = d.calcom_base_url || "";
    el.querySelector("#cc_calcom_key").value = d.calcom_api_key || "";
    el.querySelector("#cc_calcom_evt").value = d.calcom_event_type_id || "";
    el.querySelector("#cc_sheet_id").value = d.google_sheet_id || "";
    el.querySelector("#cc_hook_url").value = d.apps_script_webhook_url || "";
    el.querySelector("#cc_prof_pdf").value = d.company_profile_pdf_path || "";
  }

  function collect(el) {
    return {
      calendar_real_availability_check: el.querySelector("#cc_cal_check").checked,
      auto_google_meet_link: el.querySelector("#cc_meet").checked,
      appointment_reminder_15m: el.querySelector("#cc_rem15").checked,
      appointment_reminder_minutes: parseInt(el.querySelector("#cc_rem_min").value || "15", 10),
      gentle_followup_reminders: el.querySelector("#cc_followup").checked,
      followup_interval_days: parseInt(el.querySelector("#cc_fu_days").value || "3", 10),
      followup_send_mode: el.querySelector("#cc_fu_mode").value,
      google_sheets_sync: el.querySelector("#cc_sheets").checked,
      google_contacts_sync: el.querySelector("#cc_contacts").checked,
      apps_script_webhook: el.querySelector("#cc_appscript").checked,
      auto_send_profile_and_quote: el.querySelector("#cc_quote").checked,
      quote_send_mode: el.querySelector("#cc_q_mode").value,
      saudi_pronunciation_norm: el.querySelector("#cc_saudi_norm").checked,
      calendar_provider: el.querySelector("#cc_cal_prov").value,
      calcom_base_url: el.querySelector("#cc_calcom_url").value.trim(),
      calcom_api_key: el.querySelector("#cc_calcom_key").value.trim(),
      calcom_event_type_id: el.querySelector("#cc_calcom_evt").value.trim(),
      google_sheet_id: el.querySelector("#cc_sheet_id").value.trim(),
      apps_script_webhook_url: el.querySelector("#cc_hook_url").value.trim(),
      company_profile_pdf_path: el.querySelector("#cc_prof_pdf").value.trim()
    };
  }

  async function tryMount() {
    injectStyles();
    var existing = document.getElementById(PANEL_ID);
    if (existing) {
      if (existing.getAttribute("data-cc-lang") !== getLang()) {
        renderPanelContent(existing);
      }
      return;
    }
    var host =
      document.querySelector('[data-page="settings"]') ||
      document.querySelector("#tab-settings") ||
      document.querySelector("#settings") ||
      document.querySelector(".settings-page") ||
      document.querySelector("main");
    if (!host) return;
    var panel = document.createElement("section");
    panel.id = PANEL_ID;
    renderPanelContent(panel);
    host.appendChild(panel);
    var st = panel.querySelector("#cc_status");
    try {
      var data = await loadCare();
      LAST_DATA = data;
      hydrate(panel, data);
    } catch {
      if (st) st.textContent = I18N[getLang()].loadErr;
    }
  }

  function rerender() {
    var existing = document.getElementById(PANEL_ID);
    if (existing) renderPanelContent(existing);
  }

  new MutationObserver(function () { tryMount(); }).observe(document.documentElement, { childList: true, subtree: true });
  new MutationObserver(rerender).observe(document.documentElement, { attributes: true, attributeFilter: ["lang", "dir"] });
  window.addEventListener("ci-lang-change", rerender);
  window.addEventListener("DOMContentLoaded", tryMount);
  setTimeout(tryMount, 600);
})();
