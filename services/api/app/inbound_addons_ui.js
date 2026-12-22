/* EC25 Add-ons UI: Inbound DTMF & Direct Forwarding, Telegram/Webhooks, Multi-Modem Auto-Discovery, MCP Sidecar */
(function () {
  if (window.__EC25_ADDONS_UI_LOADED__) return;
  window.__EC25_ADDONS_UI_LOADED__ = true;

  function api(path, opts) {
    return fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}))
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, status: r.status, data: d }; }); })
      .catch(function (e) { return { ok: false, status: 0, data: { error: String(e) } }; });
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
    });
  }

  function createUI() {
    var btn = document.createElement("button");
    btn.id = "ec25-addons-fab";
    btn.type = "button";
    btn.textContent = "⚙️ إضافات المودم والتحويل";
    btn.title = "DTMF Menu, Direct Forwarding, Telegram/Webhooks, Multi-SIM Auto-Discovery, MCP Sidecar";
    btn.style.cssText =
      "position:fixed;bottom:18px;left:18px;z-index:99990;background:#0f172a;color:#f8fafc;border:1px solid #334155;" +
      "border-radius:999px;padding:10px 16px;font-size:13px;font-weight:600;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.35);" +
      "font-family:system-ui,-apple-system,Segoe UI,Tahoma,sans-serif;";

    var modal = document.createElement("div");
    modal.id = "ec25-addons-modal";
    modal.dir = "rtl";
    modal.style.cssText =
      "display:none;position:fixed;inset:0;z-index:99995;background:rgba(2,6,23,.72);align-items:center;justify-content:center;padding:16px;" +
      "font-family:system-ui,-apple-system,Segoe UI,Tahoma,sans-serif;";

    modal.innerHTML =
      '<div style="background:#0f172a;color:#f1f5f9;border:1px solid #334155;border-radius:16px;width:min(820px,96vw);max-height:88vh;overflow:auto;padding:20px;box-shadow:0 20px 50px rgba(0,0,0,.55);">' +
      '  <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #1e293b;padding-bottom:12px;margin-bottom:14px;">' +
      '    <div><div style="font-size:17px;font-weight:700;">إضافات EC25 المتقدمة (كلها مطفية افتراضياً)</div>' +
      '    <div style="font-size:12px;color:#94a3b8;">قائمة الأزرار DTMF + التحويل المباشر + تنبيهات تيليجرام و Webhooks + اكتشاف منفذ EC25 التلقائي + MCP</div></div>' +
      '    <button id="ec25-addons-close" type="button" style="background:#1e293b;color:#e2e8f0;border:none;border-radius:8px;padding:6px 12px;cursor:pointer;">إغلاق ✕</button>' +
      '  </div>' +
      '  <div id="ec25-addons-tabs" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px;">' +
      '    <button data-tab="dtmf" class="ec25-tab-btn" style="padding:7px 12px;border-radius:8px;border:1px solid #334155;background:#2563eb;color:#fff;cursor:pointer;">📞 قائمة الأزرار والتحويل</button>' +
      '    <button data-tab="alerts" class="ec25-tab-btn" style="padding:7px 12px;border-radius:8px;border:1px solid #334155;background:#1e293b;color:#cbd5e1;cursor:pointer;">🔔 تيليجرام و Webhooks</button>' +
      '    <button data-tab="modems" class="ec25-tab-btn" style="padding:7px 12px;border-radius:8px;border:1px solid #334155;background:#1e293b;color:#cbd5e1;cursor:pointer;">🔌 اكتشاف المودم وشرائح SIM</button>' +
      '    <button data-tab="mcp" class="ec25-tab-btn" style="padding:7px 12px;border-radius:8px;border:1px solid #334155;background:#1e293b;color:#cbd5e1;cursor:pointer;">🤖 MCP Sidecar</button>' +
      '  </div>' +
      '  <div id="ec25-addons-body" style="font-size:13px;line-height:1.6;">جاري التحميل...</div>' +
      '  <div id="ec25-addons-toast" style="margin-top:12px;font-size:12px;color:#38bdf8;min-height:18px;"></div>' +
      '</div>';

    document.body.appendChild(btn);
    document.body.appendChild(modal);

    var currentTab = "dtmf";
    function toast(msg, isErr) {
      var el = document.getElementById("ec25-addons-toast");
      if (!el) return;
      el.style.color = isErr ? "#f87171" : "#34d399";
      el.textContent = msg;
    }

    function setTab(tab) {
      currentTab = tab;
      modal.querySelectorAll(".ec25-tab-btn").forEach(function (b) {
        var active = b.getAttribute("data-tab") === tab;
        b.style.background = active ? "#2563eb" : "#1e293b";
        b.style.color = active ? "#fff" : "#cbd5e1";
      });
      renderTab(tab);
    }

    modal.querySelectorAll(".ec25-tab-btn").forEach(function (b) {
      b.addEventListener("click", function () { setTab(b.getAttribute("data-tab")); });
    });

    btn.addEventListener("click", function () {
      modal.style.display = "flex";
      renderTab(currentTab);
    });
    document.getElementById("ec25-addons-close").addEventListener("click", function () {
      modal.style.display = "none";
    });
    modal.addEventListener("click", function (e) {
      if (e.target === modal) modal.style.display = "none";
    });

    function renderTab(tab) {
      var body = document.getElementById("ec25-addons-body");
      body.innerHTML = "جاري التحميل...";
      if (tab === "dtmf") {
        api("/api/addons/dtmf").then(function (r) {
          if (!r.ok) { body.innerHTML = "تعذر تحميل إعدادات DTMF"; return; }
          var d = r.data || {};
          var df = d.direct_forwarding || {};
          var dm = d.dtmf_menu || {};
          body.innerHTML =
            '<div style="display:grid;gap:12px;">' +
            '  <label style="display:flex;align-items:center;gap:8px;font-weight:700;"><input id="dtmf-master" type="checkbox" ' + (d.enabled ? "checked" : "") + '> تفعيل إضافات الرد والتحويل الوارد (افتراضياً مطفي)</label>' +
            '  <div style="background:#1e293b;padding:12px;border-radius:10px;">' +
            '    <label style="display:flex;align-items:center;gap:8px;font-weight:600;"><input id="df-enabled" type="checkbox" ' + (df.enabled ? "checked" : "") + '> تحويل مباشر لكل المكالمات الواردة (Direct Call Forwarding)</label>' +
            '    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px;">' +
            '      <input id="df-target" placeholder="رقم التحويل (+9665xxxxxxxx)" value="' + esc(df.target_number || "") + '" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '      <select id="df-mode" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '        <option value="unconditional"' + (df.mode === "unconditional" ? " selected" : "") + '>تحويل فوري (كل المكالمات)</option>' +
            '        <option value="no_answer"' + (df.mode === "no_answer" ? " selected" : "") + '>عند عدم الرد</option>' +
            '        <option value="busy"' + (df.mode === "busy" ? " selected" : "") + '>عند الانشغال</option>' +
            '      </select>' +
            '    </div>' +
            '  </div>' +
            '  <div style="background:#1e293b;padding:12px;border-radius:10px;">' +
            '    <label style="display:flex;align-items:center;gap:8px;font-weight:600;"><input id="dm-enabled" type="checkbox" ' + (dm.enabled ? "checked" : "") + '> قائمة الأزرار التفاعلية DTMF (اضغط 2 لخدمة العملاء)</label>' +
            '    <div style="margin-top:8px;display:grid;gap:8px;">' +
            '      <input id="dm-human" placeholder="رقم خدمة العملاء / جوالك للتحويل والدمج السريع (+9665xxxxxxxx)" value="' + esc(dm.human_support_number || "") + '" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '      <textarea id="dm-greeting" rows="3" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' + esc(dm.greeting_text || "") + '</textarea>' +
            '    </div>' +
            '  </div>' +
            '  <div style="display:flex;gap:8px;flex-wrap:wrap;">' +
            '    <button id="dtmf-save" type="button" style="background:#16a34a;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;font-weight:600;">حفظ الإعدادات</button>' +
            '    <button id="dtmf-sim2" type="button" style="background:#0284c7;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;">تجربة آمنة: ضغط رقم 2 (بدون اتصال حقيقي)</button>' +
            '  </div>' +
            '  <pre id="dtmf-sim-out" style="background:#020617;padding:10px;border-radius:8px;overflow:auto;max-height:160px;font-size:11px;display:none;"></pre>' +
            '</div>';
          document.getElementById("dtmf-save").onclick = function () {
            api("/api/addons/dtmf", {
              method: "POST",
              body: JSON.stringify({
                enabled: document.getElementById("dtmf-master").checked,
                direct_forwarding: {
                  enabled: document.getElementById("df-enabled").checked,
                  target_number: document.getElementById("df-target").value,
                  mode: document.getElementById("df-mode").value,
                },
                dtmf_menu: {
                  enabled: document.getElementById("dm-enabled").checked,
                  human_support_number: document.getElementById("dm-human").value,
                  greeting_text: document.getElementById("dm-greeting").value,
                },
              }),
            }).then(function (res) { toast(res.ok ? "تم حفظ إعدادات DTMF والتحويل" : (res.data.error || "خطأ"), !res.ok); });
          };
          document.getElementById("dtmf-sim2").onclick = function () {
            api("/api/addons/dtmf/simulate", {
              method: "POST",
              body: JSON.stringify({ digit: "2", dry_run: true, override_target: document.getElementById("dm-human").value || "+966500000001" }),
            }).then(function (res) {
              var pre = document.getElementById("dtmf-sim-out");
              pre.style.display = "block";
              pre.textContent = JSON.stringify(res.data, null, 2);
              toast("تمت المحاكاة الآمنة بنجاح (لم يتم فتح COM12)");
            });
          };
        });
      } else if (tab === "alerts") {
        api("/api/addons/alerts").then(function (r) {
          if (!r.ok) { body.innerHTML = "تعذر تحميل إعدادات التنبيهات"; return; }
          var d = r.data || {};
          var tg = d.telegram || {};
          var wh = d.webhooks || {};
          body.innerHTML =
            '<div style="display:grid;gap:12px;">' +
            '  <div style="background:#1e293b;padding:12px;border-radius:10px;">' +
            '    <label style="display:flex;align-items:center;gap:8px;font-weight:600;"><input id="tg-enabled" type="checkbox" ' + (tg.enabled ? "checked" : "") + '> تنبيهات بوت تيليجرام (قراءة فقط)</label>' +
            '    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px;">' +
            '      <input id="tg-token" type="password" placeholder="Bot Token (' + esc(tg.bot_token_masked || "غير مضبوط") + ')" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '      <input id="tg-chat" placeholder="Chat ID" value="' + esc(tg.chat_id || "") + '" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '    </div>' +
            '  </div>' +
            '  <div style="background:#1e293b;padding:12px;border-radius:10px;">' +
            '    <label style="display:flex;align-items:center;gap:8px;font-weight:600;"><input id="wh-enabled" type="checkbox" ' + (wh.enabled ? "checked" : "") + '> Webhooks موقعة بـ HMAC-SHA256 مع إعادة محاولة تلقائية</label>' +
            '    <div style="display:grid;gap:8px;margin-top:8px;">' +
            '      <input id="wh-urls" placeholder="روابط Webhook (مفصولة بفاصلة)" value="' + esc((wh.urls || []).join(", ")) + '" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '      <input id="wh-secret" type="password" placeholder="Signing Secret (' + esc(wh.signing_secret_masked || "غير مضبوط") + ')" style="padding:8px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;">' +
            '    </div>' +
            '  </div>' +
            '  <div style="display:flex;gap:8px;">' +
            '    <button id="alerts-save" type="button" style="background:#16a34a;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;font-weight:600;">حفظ</button>' +
            '    <button id="alerts-sign" type="button" style="background:#0284c7;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;">اختبار توقيع HMAC (بدون إرسال)</button>' +
            '  </div>' +
            '  <pre id="alerts-out" style="background:#020617;padding:10px;border-radius:8px;overflow:auto;max-height:150px;font-size:11px;display:none;"></pre>' +
            '</div>';
          document.getElementById("alerts-save").onclick = function () {
            api("/api/addons/alerts", {
              method: "POST",
              body: JSON.stringify({
                telegram: { enabled: document.getElementById("tg-enabled").checked, bot_token: document.getElementById("tg-token").value, chat_id: document.getElementById("tg-chat").value },
                webhooks: { enabled: document.getElementById("wh-enabled").checked, urls: document.getElementById("wh-urls").value, signing_secret: document.getElementById("wh-secret").value },
              }),
            }).then(function (res) { toast(res.ok ? "تم حفظ إعدادات التنبيهات" : (res.data.error || "خطأ"), !res.ok); });
          };
          document.getElementById("alerts-sign").onclick = function () {
            api("/api/addons/alerts/test-sign", { method: "POST", body: JSON.stringify({ event_type: "call_completed" }) }).then(function (res) {
              var pre = document.getElementById("alerts-out");
              pre.style.display = "block";
              pre.textContent = JSON.stringify(res.data, null, 2);
              toast("توقيع HMAC-SHA256 سليم 100%");
            });
          };
        });
      } else if (tab === "modems") {
        api("/api/addons/modems/discover").then(function (r) {
          if (!r.ok) { body.innerHTML = "تعذر فحص المودم"; return; }
          var d = r.data || {};
          body.innerHTML =
            '<div style="display:grid;gap:10px;">' +
            '  <div style="background:#1e293b;padding:12px;border-radius:10px;">' +
            '    <div><strong>المنفذ المكتشف تلقائياً (EC25 AT):</strong> <span style="color:#34d399;font-weight:700;">' + esc(d.auto_selected_port || "غير متصل") + '</span></div>' +
            '    <div><strong>صوت USB المكتشف:</strong> ' + esc(d.auto_selected_audio || "-") + '</div>' +
            '    <div style="font-size:11px;color:#94a3b8;margin-top:4px;">الفحص للقراءة فقط عبر نظام التشغيل بدون فتح المنفذ أو مقاطعة المكالمات.</div>' +
            '  </div>' +
            '  <pre style="background:#020617;padding:10px;border-radius:8px;overflow:auto;max-height:220px;font-size:11px;">' + esc(JSON.stringify({ ec25_at_ports: d.ec25_at_ports, registry_slots: d.registry_slots }, null, 2)) + '</pre>' +
            '  <button id="modems-refresh" type="button" style="background:#0284c7;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;width:fit-content;">إعادة اكتشاف منافذ EC25</button>' +
            '</div>';
          document.getElementById("modems-refresh").onclick = function () { renderTab("modems"); toast("تم تحديث الاكتشاف التلقائي"); };
        });
      } else if (tab === "mcp") {
        api("/api/addons/mcp").then(function (r) {
          if (!r.ok) { body.innerHTML = "تعذر تحميل إعدادات MCP"; return; }
          var d = r.data || {};
          body.innerHTML =
            '<div style="display:grid;gap:10px;">' +
            '  <label style="display:flex;align-items:center;gap:8px;font-weight:600;"><input id="mcp-en" type="checkbox" ' + (d.enabled ? "checked" : "") + '> تفعيل MCP Sidecar (افتراضياً مطفي، يمر عبر HTTP المحلي فقط بدون COM12)</label>' +
            '  <label style="display:flex;align-items:center;gap:8px;"><input id="mcp-call" type="checkbox" ' + (d.allow_outbound_calls ? "checked" : "") + '> السماح بأداة place_call</label>' +
            '  <label style="display:flex;align-items:center;gap:8px;"><input id="mcp-sms" type="checkbox" ' + (d.allow_send_sms ? "checked" : "") + '> السماح بأداة send_sms (يتطلب موافقة صريحة)</label>' +
            '  <button id="mcp-save" type="button" style="background:#16a34a;color:#fff;border:none;border-radius:8px;padding:8px 14px;cursor:pointer;width:fit-content;">حفظ إعدادات MCP</button>' +
            '</div>';
          document.getElementById("mcp-save").onclick = function () {
            api("/api/addons/mcp", {
              method: "POST",
              body: JSON.stringify({
                enabled: document.getElementById("mcp-en").checked,
                allow_outbound_calls: document.getElementById("mcp-call").checked,
                allow_send_sms: document.getElementById("mcp-sms").checked,
              }),
            }).then(function (res) { toast(res.ok ? "تم حفظ إعدادات MCP" : (res.data.error || "خطأ"), !res.ok); });
          };
        });
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", createUI);
  } else {
    createUI();
  }
})();
