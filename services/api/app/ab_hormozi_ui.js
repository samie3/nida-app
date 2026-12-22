/* Compact Icon-First RTL Hormozi Persuasion & Auto-Winning A/B Testing UI */
(function () {
  if (window.__abHormoziLoaded) return;
  window.__abHormoziLoaded = true;

  var API_PREFIX = null;
  var state = { open: false, data: null, adding: false };

  function detectApiPrefix() {
    if (API_PREFIX) return Promise.resolve(API_PREFIX);
    var candidates = ['/api/ab-testing', '/api/v1/ab-testing'];
    return (function next(i) {
      if (i >= candidates.length) { API_PREFIX = '/api/ab-testing'; return Promise.resolve(API_PREFIX); }
      return fetch(candidates[i] + '/status', { cache: 'no-store' })
        .then(function (r) { if (r.ok) { API_PREFIX = candidates[i]; return API_PREFIX; } return next(i + 1); })
        .catch(function () { return next(i + 1); });
    })(0);
  }

  function api(path, opts) {
    return detectApiPrefix().then(function (pfx) {
      return fetch(pfx + path, Object.assign({
        headers: { 'Content-Type': 'application/json' },
        cache: 'no-store'
      }, opts || {})).then(function (r) { return r.json(); });
    });
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }

  var style = document.createElement('style');
  style.textContent = [
    '#ab-fab{position:fixed;bottom:18px;left:18px;z-index:9990;display:flex;align-items:center;gap:8px;',
    'background:#0f172a;color:#f8fafc;border:1px solid rgba(148,163,184,.28);border-radius:999px;',
    'padding:8px 14px;font:600 13px/1 system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;',
    'box-shadow:0 8px 24px rgba(15,23,42,.28);cursor:pointer;direction:rtl;transition:transform .15s}',
    '#ab-fab:hover{transform:translateY(-2px)}',
    '#ab-fab .dot{width:8px;height:8px;border-radius:50%;background:#22c55e}',
    '#ab-fab .dot.off{background:#64748b}',
    '#ab-drawer{position:fixed;top:0;left:0;bottom:0;width:min(460px,95vw);z-index:9995;',
    'background:#0b1120;color:#e2e8f0;border-right:1px solid rgba(148,163,184,.2);',
    'box-shadow:8px 0 32px rgba(0,0,0,.45);display:none;flex-direction:column;direction:rtl;',
    'font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif}',
    '#ab-drawer.open{display:flex}',
    '.ab-hdr{display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid rgba(148,163,184,.16)}',
    '.ab-hdr h3{margin:0;font-size:15px;display:flex;align-items:center;gap:8px;color:#fff}',
    '.ab-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 16px;background:rgba(30,41,59,.65);border-bottom:1px solid rgba(148,163,184,.12);font-size:12px}',
    '.ab-body{flex:1;overflow-y:auto;padding:12px 16px;display:flex;flex-direction:column;gap:10px}',
    '.ab-card{background:#111c33;border:1px solid rgba(148,163,184,.16);border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:8px}',
    '.ab-card.win{border-color:#f59e0b;box-shadow:0 0 0 1px rgba(245,158,11,.35)}',
    '.ab-row{display:flex;align-items:center;justify-content:space-between;gap:8px}',
    '.ab-badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700}',
    '.ab-badge.win{background:rgba(245,158,11,.18);color:#fbbf24}',
    '.ab-badge.muted{background:rgba(148,163,184,.14);color:#cbd5e1}',
    '.ab-metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;text-align:center}',
    '.ab-m{background:rgba(15,23,42,.7);border-radius:8px;padding:6px 4px}',
    '.ab-m b{display:block;font-size:13px;color:#fff}',
    '.ab-m span{font-size:10px;color:#94a3b8}',
    '.ab-prog{height:5px;border-radius:99px;background:#1e293b;overflow:hidden}',
    '.ab-prog>i{display:block;height:100%;background:linear-gradient(90deg,#10b981,#f59e0b)}',
    '.ab-script{font-size:12px;color:#cbd5e1;background:rgba(15,23,42,.55);padding:8px 10px;border-radius:8px;line-height:1.55}',
    '.ab-btn{background:#1e293b;color:#f8fafc;border:1px solid rgba(148,163,184,.24);border-radius:8px;padding:6px 10px;font-size:12px;cursor:pointer;display:inline-flex;align-items:center;gap:5px}',
    '.ab-btn:hover{background:#334155}',
    '.ab-btn.pri{background:#0284c7;border-color:#0284c7}',
    '.ab-form{background:#0f172a;border:1px solid rgba(148,163,184,.2);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:8px}',
    '.ab-form input,.ab-form textarea{width:100%;box-sizing:border-box;background:#1e293b;color:#fff;border:1px solid rgba(148,163,184,.22);border-radius:8px;padding:7px 9px;font-size:12px;font-family:inherit}'
  ].join('');
  document.head.appendChild(style);

  var ICON_AB = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 3h5v5"/><path d="M8 3H3v5"/><path d="M12 22v-8.3a4 4 0 0 0-1.172-2.872L3 3"/><path d="m15 9 6-6"/></svg>';
  var ICON_TROPHY = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/><path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/><path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/><path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/></svg>';
  var ICON_LOCK = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';

  var fab = document.createElement('button');
  fab.id = 'ab-fab';
  fab.type = 'button';
  fab.title = 'اختبار A/B الذكي (أسلوب هورموزي)';
  fab.innerHTML = '<span class="dot"></span>' + ICON_AB + '<span>A/B</span>';

  var drawer = document.createElement('aside');
  drawer.id = 'ab-drawer';

  document.body.appendChild(fab);
  document.body.appendChild(drawer);

  fab.onclick = function () {
    state.open = !state.open;
    drawer.classList.toggle('open', state.open);
    if (state.open) load();
  };

  function load() {
    api('/status').then(function (d) {
      state.data = d;
      var dot = fab.querySelector('.dot');
      if (dot) dot.classList.toggle('off', !d.enabled);
      render();
    }).catch(function () {});
  }

  function render() {
    var d = state.data;
    if (!d) { drawer.innerHTML = '<div class="ab-hdr"><h3>' + ICON_AB + ' A/B</h3></div><div class="ab-body">...</div>'; return; }
    var win = d.winner;
    var html = '';
    html += '<div class="ab-hdr"><h3>' + ICON_AB + '<span>اختبار A/B · هورموزي</span></h3>';
    html += '<div style="display:flex;gap:6px">';
    html += '<button class="ab-btn" id="ab-add-btn" title="إضافة صيغة">+</button>';
    html += '<button class="ab-btn" id="ab-reset-btn" title="تصفير">↺</button>';
    html += '<button class="ab-btn" id="ab-close-btn" title="إغلاق">✕</button>';
    html += '</div></div>';

    html += '<div class="ab-bar">';
    html += '<label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" id="ab-en" ' + (d.enabled ? 'checked' : '') + '> <b>' + (d.enabled ? 'مفعّل' : 'متوقف') + '</b></label>';
    html += '<span class="ab-badge muted">' + Math.round((d.exploit_rate || 0.8) * 100) + '% للفائز · ' + Math.round((d.explore_rate || 0.2) * 100) + '% اختبار</span>';
    html += '<span class="ab-badge muted">' + (d.totals ? d.totals.impressions : 0) + ' محاولة</span>';
    html += '</div>';

    html += '<div class="ab-body">';
    // Empty state: the scripts speak with the company's own products and agent. Link to where they are added.
    var co = d.company || {};
    if (co.has_products === false || co.has_agent === false) {
      var pfx = /^\/(ar|en)(\/|$)/.test(location.pathname) ? location.pathname.slice(0, 3) : '/ar';
      html += '<div class="ab-card" style="border-color:rgba(20,184,166,.45)">';
      html += '<b style="color:#5eead4">أكمل بيانات نشاطك</b>';
      html += '<span style="font-size:12px;color:#cbd5e1">الرسائل تطلع باسم شركتك ومنتجاتها. ';
      if (co.has_products === false) html += 'أضف منتجاتك وخدماتك عشان تنذكر في العروض. ';
      if (co.has_agent === false) html += 'وأضف موظفك الذكي عشان يعرّف بنفسه باسمه.';
      html += '</span><div style="display:flex;gap:6px;flex-wrap:wrap">';
      if (co.has_products === false) html += '<a class="ab-btn" href="' + esc(pfx + (co.setup_href || '/workspace')) + '">الخدمات والمنتجات</a>';
      if (co.has_agent === false) html += '<a class="ab-btn" href="' + esc(pfx + (co.agent_href || '/agent-studio')) + '">استوديو الموظف الذكي</a>';
      html += '</div></div>';
    }
    if (state.adding) {
      html += '<div class="ab-form">';
      html += '<input id="ab-f-name" placeholder="اسم الصيغة (مثال: خطاف التوفير السريع)">';
      html += '<textarea id="ab-f-call" rows="2" placeholder="افتتاحية المكالمة باللهجة السعودية..."></textarea>';
      html += '<textarea id="ab-f-msg" rows="2" placeholder="افتتاحية الرسالة/التعليق (اختياري)..."></textarea>';
      html += '<div class="ab-row"><button class="ab-btn pri" id="ab-f-save">حفظ الصيغة</button><button class="ab-btn" id="ab-f-cancel">إلغاء</button></div>';
      html += '</div>';
    }

    (d.variants || []).forEach(function (v) {
      var isWin = v.is_winner;
      html += '<div class="ab-card ' + (isWin ? 'win' : '') + '">';
      html += '<div class="ab-row"><div><b>' + esc(v.name) + '</b></div><div style="display:flex;gap:5px;align-items:center">';
      if (isWin) html += '<span class="ab-badge win">' + ICON_TROPHY + ' الفائز</span>';
      html += '<button class="ab-btn" data-lock="' + esc(v.id) + '" title="' + (v.is_locked ? 'فك التثبيت' : 'تثبيت كفائز') + '">' + ICON_LOCK + (v.is_locked ? ' مثبّت' : '') + '</button>';
      html += '</div></div>';
      html += '<div class="ab-prog"><i style="width:' + Math.min(100, Math.max(0, v.score || 0)) + '%"></i></div>';
      html += '<div class="ab-metrics">';
      html += '<div class="ab-m"><b>' + esc(v.score) + '</b><span>النتيجة</span></div>';
      html += '<div class="ab-m"><b>' + esc(v.attention_hold_pct) + '%</b><span>جذب الانتباه</span></div>';
      html += '<div class="ab-m"><b>' + esc(v.conversion_pct) + '%</b><span>التحويل</span></div>';
      html += '<div class="ab-m"><b>' + esc(v.impressions) + '</b><span>المرات</span></div>';
      html += '</div>';
      html += '<div class="ab-script">' + esc(v.call_script) + '</div>';
      html += '</div>';
    });
    html += '</div>';
    drawer.innerHTML = html;

    var closeBtn = drawer.querySelector('#ab-close-btn');
    if (closeBtn) closeBtn.onclick = function () { state.open = false; drawer.classList.remove('open'); };
    var enCb = drawer.querySelector('#ab-en');
    if (enCb) enCb.onchange = function () {
      api('/toggle', { method: 'POST', body: JSON.stringify({ enabled: enCb.checked }) }).then(load);
    };
    var addBtn = drawer.querySelector('#ab-add-btn');
    if (addBtn) addBtn.onclick = function () { state.adding = !state.adding; render(); };
    var resetBtn = drawer.querySelector('#ab-reset-btn');
    if (resetBtn) resetBtn.onclick = function () {
      api('/reset', { method: 'POST', body: JSON.stringify({}) }).then(load);
    };
    var saveBtn = drawer.querySelector('#ab-f-save');
    if (saveBtn) saveBtn.onclick = function () {
      var name = (drawer.querySelector('#ab-f-name').value || '').trim();
      var callS = (drawer.querySelector('#ab-f-call').value || '').trim();
      var msgS = (drawer.querySelector('#ab-f-msg').value || '').trim();
      if (!name || !callS) return;
      api('/variants', { method: 'POST', body: JSON.stringify({ name: name, call_script: callS, msg_script: msgS || callS }) })
        .then(function () { state.adding = false; load(); });
    };
    var cancelBtn = drawer.querySelector('#ab-f-cancel');
    if (cancelBtn) cancelBtn.onclick = function () { state.adding = false; render(); };

    drawer.querySelectorAll('[data-lock]').forEach(function (btn) {
      btn.onclick = function () {
        var vid = btn.getAttribute('data-lock');
        var nextLock = (d.locked_variant_id === vid) ? '' : vid;
        api('/toggle', { method: 'POST', body: JSON.stringify({ locked_variant_id: nextLock }) }).then(load);
      };
    });
  }

  // Initial silent badge sync
  setTimeout(load, 1200);
})();
