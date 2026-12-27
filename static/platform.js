/* MIKOcfg 1.0.5 — платформенный слой: авторизация, конфигурации, MikoPBX, админка.
   Работает рядом с редактором (window.MikoRouting) и обращается к /api/*. */
(() => {
  'use strict';

  const ICONS = {
    logo: '<path d="M8 8v16M8 16c0-4.2 3.8-6.4 8.4-6.4h3.1c4 0 6.2 2.7 6.2 6.4s-2.2 6.4-6.2 6.4h-3.5"/><circle cx="8" cy="7.5" r="2.1" fill="currentColor" stroke="none"/><circle cx="26" cy="16" r="2.4" fill="currentColor" stroke="none"/><circle cx="16" cy="22.4" r="1.8" fill="currentColor" stroke="none"/>',
    layout: '<rect x="3" y="4" width="6" height="5" rx="1.8"/><rect x="15" y="4" width="6" height="5" rx="1.8"/><rect x="9" y="15" width="6" height="5" rx="1.8"/><path d="M6 9v3h12V9M12 12v3"/>',
    configs: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>',
    server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7.5h.01M7 17h.01M11 7.5h6M11 17h4"/>',
    shield: '<path d="M12 22s8-3.5 8-10V5l-8-3-8 3v7c0 6.5 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    sliders: '<path d="M4 6h10M18 6h2M4 12h3M11 12h9M4 18h8M16 18h4"/><circle cx="16" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="14" cy="18" r="2"/>',
    save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
    user: '<path d="M20 21a8 8 0 0 0-16 0"/><circle cx="12" cy="7" r="4"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v5M14 11v5"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
    external: '<path d="M15 3h6v6M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/>',
    edit: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z"/>',
    check: '<path d="m5 12 4.5 4.5L19 7"/>',
    alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.8 2.4 17.4A2 2 0 0 0 4.1 20.4h15.8a2 2 0 0 0 1.7-3L13.7 3.8a2 2 0 0 0-3.4 0z"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    mail: '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="m22 7-10 6L2 7"/>',
    chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8M8 13h5"/>',
    webhook: '<circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.3 10.9 15.8 7M8.3 13.1l7.5 3.9"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M14 9l2 2"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
    shieldCheck: '<path d="M12 22s8-3.5 8-10V5l-8-3-8 3v7c0 6.5 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
    phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.4 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/>',
    play: '<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>',
  };

  function icon(name, cls) {
    return `<svg${cls ? ` class="${cls}"` : ''} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`;
  }
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const attr = esc;

  const emptyCallView = () => ({
    servers: [], serverId: null, filters: null, items: [], pagination: null,
    summary: null, summaryError: '', loading: false, error: '', requestSeq: 0,
    report: { enabled: false, smtp_ready: false, available: false, recipient: '' },
  });

  const state = {
    user: null, csrf: null, view: 'editor', currentConfig: null,
    configs: [], configUsed: 0, configLimit: 3,
    servers: [], adminServers: [], adminUsers: [], baselines: [], settings: null,
    callView: emptyCallView(),
    modalResolve: null,
  };

  function initials(nameOrUser) {
    const text = typeof nameOrUser === 'string' ? nameOrUser : (nameOrUser?.full_name || nameOrUser?.username || '?');
    return text.trim().split(/\s+/).slice(0, 2).map((p) => p[0] || '').join('').toUpperCase() || '?';
  }

  function fmtDate(value, withTime = true) {
    if (!value) return '—';
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleString('ru-RU', withTime ? { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' } : { day: '2-digit', month: 'long', year: 'numeric' });
  }

  function toast(message, type = 'info', duration = 3600) {
    const host = $('#pToasts'); if (!host) return;
    const el = document.createElement('div'); el.className = `ptoast ${type === 'error' ? 'is-error' : ''}`;
    const ic = type === 'error' ? 'alert' : type === 'success' ? 'check' : 'info';
    el.innerHTML = `${icon(ic)}<span></span>`; $('span', el).textContent = String(message || '');
    host.appendChild(el); while (host.children.length > 4) host.firstElementChild.remove();
    let dead = false; const kill = () => { if (dead) return; dead = true; el.classList.add('is-leaving'); setTimeout(() => el.remove(), 240); };
    el.addEventListener('click', kill); setTimeout(kill, duration);
  }

  async function api(path, options = {}) {
    const opts = { method: 'GET', credentials: 'same-origin', ...options };
    opts.headers = { Accept: 'application/json', ...(options.headers || {}) };
    if (state.csrf) opts.headers['X-CSRF-Token'] = state.csrf;
    if (opts.body !== undefined && opts.body !== null && !(opts.body instanceof Blob) && typeof opts.body !== 'string') {
      opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.body);
    }
    let resp;
    try { resp = await fetch(path, opts); } catch (e) { const err = new Error('Нет связи с сервером MIKOcfg.'); err.status = 0; throw err; }
    let data = null;
    const ct = resp.headers.get('content-type') || '';
    if (ct.includes('application/json')) { try { data = await resp.json(); } catch (_) { data = null; } }
    if (!resp.ok) {
      const err = new Error((data && data.error) || `Ошибка сервера (${resp.status})`);
      err.status = resp.status; err.data = data;
      if (resp.status === 401 && !options.skipAuthRedirect) { handleSignedOut(); }
      throw err;
    }
    return data;
  }

  // ── Разметка платформенного слоя ──────────────────────────────────────────
  const rootHTML = `
  <div id="pRoot">
    <div class="p-loading" id="pLoading"><div class="spinner"></div><strong>Загружаем MIKOcfg…</strong><span>Проверяем сессию и права доступа</span></div>

    <section class="pauth" id="pAuth" hidden aria-label="Вход в MIKOcfg">
      <div class="pauth-shell">
        <div class="pauth-promo">
          <div class="pauth-brandline">
            <span class="pbrand-mark">${icon('logo')}</span>
            <span class="pbrand-name">MIKOcfg</span><span class="pbrand-ver">1.0.5</span>
          </div>
          <h1>Маршруты звонков.<br><em>Собрано. Проверено. В MikoPBX.</em></h1>
          <p class="pauth-lead">Визуальный конструктор и защищённый шлюз обмена настройками MikoPBX: соберите схему, проверьте логику, сохраните конфигурацию и перенесите её в телефонную станцию.</p>
          <div class="pauth-features">
            <div class="pauth-feature">${icon('layout')}<div><b>Игровое поле</b><span>9 типов блоков, порты, bezier-связи и проверка маршрута</span></div></div>
            <div class="pauth-feature">${icon('configs')}<div><b>Личные конфигурации</b><span>Копии, ревизии и лимиты, назначенные администратором</span></div></div>
            <div class="pauth-feature">${icon('server')}<div><b>Обмен с MikoPBX</b><span>REST API v3 и файл резервной копии формата MikoPBX</span></div></div>
            <div class="pauth-feature">${icon('shield')}<div><b>Роли и доступ</b><span>Администратор, пользователи, API-подключения и уведомления</span></div></div>
          </div>
          <div class="pauth-diagram" aria-hidden="true">
            <span class="pauth-node" style="--ar: 197, 245, 95">${icon('layout')} Входящий звонок</span><span class="pauth-arrow">→</span>
            <span class="pauth-node" style="--ar: 182, 152, 255">${icon('configs')} IVR-меню</span><span class="pauth-arrow">→</span>
            <span class="pauth-node" style="--ar: 95, 217, 245">${icon('server')} Очередь</span><span class="pauth-arrow">→</span>
            <span class="pauth-node" style="--ar: 255, 123, 136">${icon('check')} MikoPBX</span>
          </div>
        </div>
        <div class="pauth-side">
          <form class="pauth-card" id="pLoginForm" autocomplete="off">
            <p class="peyebrow">Вход в систему</p>
            <h2>С возвращением!</h2>
            <p>Войдите, чтобы открыть свои конфигурации и подключения к MikoPBX.</p>
            <div class="pfield"><label class="plabel" for="pLoginUser">Логин или email</label><input class="pinput" id="pLoginUser" name="login" type="text" autocomplete="username" autocapitalize="off" spellcheck="false" placeholder="admin или admin@example.ru" required></div>
            <div class="pfield" style="margin-top:12px"><label class="plabel" for="pLoginPass">Пароль</label><input class="pinput" id="pLoginPass" name="password" type="password" autocomplete="current-password" placeholder="Ваш пароль" required></div>
            <div class="pform-error" id="pLoginError" hidden role="alert"></div>
            <button class="pbtn pbtn-primary pbtn-block" id="pLoginSubmit" type="submit" style="margin-top:16px;min-height:43px">${icon('arrow')} Войти в MIKOcfg</button>
            <div class="pauth-note">${icon('info')}<span>Нет доступа или забыли пароль? Обратитесь к администратору MIKOcfg — он создаст учётную запись и назначит серверы MikoPBX.</span></div>
            <div class="pauth-version">Версия 1.0.5 · MikoPBX ready · pbx.dgek.ru</div>
          </form>
        </div>
      </div>
    </section>

    <header class="pbar" id="pBar" hidden>
      <div class="pbar-brand"><span class="pbar-logo">${icon('logo')}</span><span class="pbar-name">MIKOcfg</span><span class="pbar-ver">1.0.5</span></div>
      <nav class="pbar-nav" aria-label="Разделы MIKOcfg">
        <button class="pnav-btn" type="button" data-pnav="editor">${icon('layout')}Конструктор</button>
        <button class="pnav-btn" type="button" data-pnav="configs">${icon('configs')}Конфигурации</button>
        <button class="pnav-btn" type="button" data-pnav="servers">${icon('server')}MikoPBX</button>
        <button class="pnav-btn" type="button" data-pnav="calls">${icon('phone')}Звонки</button>
        <button class="pnav-btn" type="button" data-pnav="admin" data-admin-only hidden>${icon('shield')}Администрирование</button>
        <button class="pnav-btn" type="button" data-pnav="settings" data-admin-only hidden>${icon('sliders')}Настройки</button>
      </nav>
      <div class="pbar-right">
        <span class="pbar-current" id="pCurrentConfig"></span>
        <button class="pbar-save" id="pSaveBtn" type="button" title="Сохранить текущую схему в MIKOcfg">${icon('save')}<span>Сохранить</span></button>
        <div class="pbar-user-wrap">
          <button class="pbar-user-btn" id="pUserBtn" type="button" aria-haspopup="true" aria-expanded="false"><span class="pbar-avatar" id="pAvatar">A</span><span class="pbar-uname" id="pUserName"></span>${icon('chevron')}</button>
          <div class="pbar-menu" id="pUserMenu" hidden>
            <div class="pbar-menu-head"><strong id="pMenuName"></strong><span id="pMenuEmail"></span></div>
            <button type="button" data-pnav="profile">${icon('user')}Профиль и пароль</button>
            <button type="button" id="pLogoutBtn" class="danger">${icon('logout')}Выйти</button>
          </div>
        </div>
      </div>
    </header>

    <section class="platform-view" id="pv-configs" aria-label="Конфигурации"></section>
    <section class="platform-view" id="pv-servers" aria-label="MikoPBX"></section>
    <section class="platform-view" id="pv-calls" aria-label="Звонки"></section>
    <section class="platform-view" id="pv-admin" aria-label="Администрирование"></section>
    <section class="platform-view" id="pv-settings" aria-label="Настройки"></section>
    <section class="platform-view" id="pv-profile" aria-label="Профиль"></section>

    <div class="pmodal-root" id="pModalRoot" hidden></div>
    <div class="p-toasts" id="pToasts" role="status" aria-live="polite"></div>
  </div>`;

  document.body.insertAdjacentHTML('afterbegin', rootHTML);
  document.body.classList.remove('platform-booting');

  // ── Модальные окна и подтверждения ────────────────────────────────────────
  function closeModal() {
    const root = $('#pModalRoot'); if (!root) return;
    root.hidden = true; root.innerHTML = '';
    if (state.modalResolve) { const r = state.modalResolve; state.modalResolve = null; r(false); }
  }

  function openModal({ title, subtitle = '', body = '', footer = '', wide = false, web = false, onMount = null }) {
    const root = $('#pModalRoot');
    root.innerHTML = `<div class="pmodal${wide ? ' is-wide' : ''}${web ? ' is-web' : ''}" role="dialog" aria-modal="true" aria-label="${attr(title)}">
      <div class="pmodal-head"><div><h3>${esc(title)}</h3>${subtitle ? `<p>${esc(subtitle)}</p>` : ''}</div><button class="pmodal-close" type="button" data-pclose aria-label="Закрыть">${icon('close')}</button></div>
      <div class="pmodal-body">${body}</div>${footer ? `<div class="pmodal-foot">${footer}</div>` : ''}</div>`;
    root.hidden = false;
    root.onclick = (e) => { if (e.target === root) closeModal(); };
    const x = root.querySelector('[data-pclose]'); if (x) x.addEventListener('click', closeModal);
    if (onMount) onMount(root);
    setTimeout(() => { const f = root.querySelector('.pmodal-body input:not([type=hidden]):not([disabled]), .pmodal-body select, .pmodal-body textarea'); if (f) f.focus({ preventScroll: true }); }, 60);
    return root;
  }

  function confirmModal({ title, text, confirmLabel = 'Подтвердить', danger = false }) {
    return new Promise((resolve) => {
      state.modalResolve = resolve;
      const root = openModal({
        title, body: `<p style="margin:0;color:#9eacc9;font-size:12px;line-height:1.65">${esc(text)}</p>`,
        footer: `<button class="pbtn pbtn-ghost" type="button" data-pno>Отмена</button><button class="pbtn ${danger ? 'pbtn-danger' : 'pbtn-primary'}" type="button" data-pyes>${esc(confirmLabel)}</button>`,
      });
      root.querySelector('[data-pno]').addEventListener('click', closeModal);
      root.querySelector('[data-pyes]').addEventListener('click', () => {
        const r = state.modalResolve; state.modalResolve = null; root.hidden = true; root.innerHTML = ''; if (r) r(true);
      });
    });
  }

  // ── Сессия, вход, навигация ───────────────────────────────────────────────
  function applyUser(user) {
    state.user = user;
    const admin = user && user.role === 'admin';
    $$('[data-admin-only]').forEach((el) => { el.hidden = !admin; });
    if (user) {
      $('#pAvatar').textContent = initials(user);
      $('#pUserName').textContent = user.full_name || user.username;
      $('#pMenuName').textContent = user.full_name || user.username;
      $('#pMenuEmail').textContent = `${user.email} · ${user.role === 'admin' ? 'администратор' : 'пользователь'}`;
    }
  }

  function handleSignedOut() {
    state.user = null; state.csrf = null; state.currentConfig = null;
    state.callView = emptyCallView();
    // Не оставляем схему предыдущего пользователя в памяти редактора.
    try {
      if (window.MikoRouting && window.MikoRouting.isReady && window.MikoRouting.isReady()) {
        window.MikoRouting.importJSON(JSON.stringify({ version: 1, nodes: [], edges: [] }));
      }
    } catch (_) {}
    document.body.classList.remove('platform-authed', 'palette-open', 'inspector-open');
    document.body.removeAttribute('data-platform-view');
    $('#pBar').hidden = true; $('#pAuth').hidden = false; $('#pLoading').hidden = true;
    $('#pUserMenu').hidden = true;
    closeModal();
  }

  function showAuth(message) {
    $('#pAuth').hidden = false; $('#pLoading').hidden = true; $('#pBar').hidden = true;
    document.body.classList.remove('platform-authed');
    const loginBtn = $('#pLoginSubmit');
    if (loginBtn) { loginBtn.disabled = false; loginBtn.innerHTML = `${icon('arrow')} Войти в MIKOcfg`; }
    if (message) { const e = $('#pLoginError'); e.textContent = message; e.hidden = false; }
    setTimeout(() => $('#pLoginUser')?.focus(), 80);
  }

  function updateCurrentChip() {
    const chip = $('#pCurrentConfig');
    if (!chip) return;
    const isDemo = Boolean(window.MikoRouting && typeof window.MikoRouting.isDemo === 'function' && window.MikoRouting.isDemo());
    chip.textContent = state.currentConfig ? state.currentConfig.name : (isDemo ? 'Пример' : 'Новая конфигурация');
    chip.title = state.currentConfig
      ? `Текущая конфигурация: ${state.currentConfig.name}`
      : (isDemo ? 'Открыт демонстрационный пример' : 'Текущая схема ещё не сохранена в MIKOcfg');
  }

  async function ensureEditorReady(timeout = 25000) {
    const started = Date.now();
    while (Date.now() - started < timeout) {
      if (window.MikoRouting && window.MikoRouting.isReady && window.MikoRouting.isReady()) return;
      const boot = document.getElementById('bootOverlay');
      if (boot && boot.classList.contains('is-error')) {
        throw new Error('Редактор не смог загрузиться: проверьте доступ к cdn.jsdelivr.net и обновите страницу.');
      }
      await new Promise((resolve) => setTimeout(resolve, 120));
    }
    throw new Error('Редактор ещё загружается. Попробуйте ещё раз через несколько секунд.');
  }

  async function enterApp(user, csrf, view = 'editor', openStart = false) {
    applyUser(user); state.csrf = csrf;
    document.body.classList.add('platform-authed');
    $('#pAuth').hidden = true; $('#pLoading').hidden = true; $('#pBar').hidden = false;
    updateCurrentChip();
    if (openStart) await openStartSchema();
    else await showView(view);
  }

  async function showView(view) {
    const adminOnly = ['admin', 'settings'].includes(view);
    if (adminOnly && state.user?.role !== 'admin') view = 'configs';
    state.view = view;
    document.body.dataset.platformView = view;
    $$('.pnav-btn').forEach((b) => b.classList.toggle('is-active', b.dataset.pnav === view));
    const activeNav = $('.pnav-btn.is-active');
    const navBox = activeNav?.parentElement;
    if (activeNav && navBox && navBox.scrollWidth > navBox.clientWidth) {
      const navRect = navBox.getBoundingClientRect(), btnRect = activeNav.getBoundingClientRect(), margin = 12;
      if (btnRect.right > navRect.right - margin) navBox.scrollLeft += btnRect.right - (navRect.right - margin);
      else if (btnRect.left < navRect.left + margin) navBox.scrollLeft -= (navRect.left + margin) - btnRect.left;
    }
    $('#pUserMenu').hidden = true; $('#pUserBtn').setAttribute('aria-expanded', 'false');
    window.scrollTo(0, 0);
    if (view === 'configs') await loadConfigsView();
    else if (view === 'servers') await loadServersView();
    else if (view === 'calls') await loadCallsView();
    else if (view === 'admin') await loadAdminView();
    else if (view === 'settings') await loadSettingsView();
    else if (view === 'profile') await loadProfileView();
    else if (view === 'editor') { setTimeout(() => window.dispatchEvent(new Event('resize')), 50); }
  }

  // ── Просмотр конфигураций ────────────────────────────────────────────────
  async function loadConfigsView() {
    const wrap = $('#pv-configs');
    try {
      const [data] = await Promise.all([api('/api/configs')]);
      state.configs = data.items || []; state.configUsed = data.used; state.configLimit = data.limit;
      renderConfigsView(wrap);
    } catch (e) { wrap.innerHTML = `<div class="pv-wrap"><div class="pform-error">${esc(e.message)}</div></div>`; }
  }

  function renderConfigsView(wrap) {
    const admin = state.user?.role === 'admin';
    const cards = state.configs.map((c) => {
      const canCopy = state.configUsed < state.configLimit;
      return `<article class="pconfig-card" data-config-id="${c.id}">
        <div class="pconfig-top"><span class="pconfig-icon">${icon('layout')}</span><span class="pbadge ${c.blocks > 0 ? 'pbadge-ok' : 'pbadge-muted'}">${c.blocks > 0 ? 'Схема собрана' : 'Пустая'}</span></div>
        <h3 class="pconfig-name">${esc(c.name)}</h3>
        <p class="pconfig-desc ${c.description ? '' : 'is-empty'}">${esc(c.description || 'Без описания')}</p>
        <div class="pconfig-meta"><span class="pbadge">${c.blocks} блоков</span><span class="pbadge">${c.edges} связей</span><span class="pbadge">ревизия ${c.revision}</span>${c.is_default ? '<span class="pbadge pbadge-ok">По умолчанию</span>' : ''}<span class="pbadge pbadge-muted">${esc(fmtDate(c.updated_at))}</span></div>
        ${state.configs.length > 1 ? `<label class="pcheck-row pconfig-default"><input type="checkbox" data-default-cfg="${c.id}" ${c.is_default ? 'checked' : ''}><span>Конфигурация по умолчанию</span></label>` : ''}
        <div class="pconfig-actions">
          <button class="pbtn pbtn-primary pbtn-sm" type="button" data-cact="open" data-id="${c.id}">${icon('edit')} Открыть</button>
          <button class="pbtn pbtn-soft pbtn-sm" type="button" data-cact="exchange" data-id="${c.id}">${icon('server')} MikoPBX</button>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-cact="copy" data-id="${c.id}" ${canCopy ? '' : 'disabled title="Достигнут лимит копий"'}>${icon('copy')} Копия</button>
          <span class="grow"></span>
          <button class="pbtn pbtn-ghost pbtn-sm pbtn-icon" type="button" data-cact="json" data-id="${c.id}" title="Скачать JSON" aria-label="Скачать JSON">${icon('download')}</button>
          <button class="pbtn pbtn-danger pbtn-sm pbtn-icon" type="button" data-cact="delete" data-id="${c.id}" title="Удалить конфигурацию" aria-label="Удалить конфигурацию">${icon('trash')}</button>
        </div></article>`;
    }).join('');
    const planWarn = state.configs.reduce((n, c) => n + (c.warnings?.length || 0), 0);
    wrap.innerHTML = `<div class="pv-wrap">
      <div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Личная библиотека</p><h1 class="pv-title">Мои конфигурации</h1><p class="pv-sub">Сохраняйте схемы маршрутизации, создавайте копии в пределах лимита и передавайте их в MikoPBX файлом резервной копии; прямое применение через REST API доступно администратору. Лимит копий задаёт администратор в настройках.</p></div>
        <div class="pv-actions"><span class="pbadge ${state.configUsed >= state.configLimit ? 'pbadge-warn' : 'pbadge-ok'}">${icon('copy')} Использовано ${state.configUsed} из ${state.configLimit} копий</span><button class="pbtn pbtn-primary" type="button" data-cact="new">${icon('plus')} Новая конфигурация</button></div></div>
      ${state.configs.length ? `<div class="pconfigs-grid">${cards}</div>` : `<div class="pempty"><div class="pempty-icon">${icon('configs')}</div><h3>Здесь появятся ваши схемы</h3><p>Откройте конструктор, соберите маршрут и нажмите «Сохранить» в верхней панели MIKOcfg. Можно также создать пустую конфигурацию и наполнить её блоками.</p><button class="pbtn pbtn-primary" type="button" data-cact="new">${icon('plus')} Создать первую конфигурацию</button></div>`}
      <div class="pcallout" style="margin-top:16px">${icon('info')}<span><b>Как перенести в MikoPBX:</b> откройте «MikoPBX» у нужной конфигурации. Для пользователя доступен файл <span class="pcode">.tar</span> — его загружает администратор через «Резервное копирование → Загрузить резервную копию». Прямое применение через API v3 доступно только администратору MikoPBX.${planWarn ? ` В сохранённых схемах есть ${planWarn} замечаний плана обмена — они будут показаны перед экспортом.` : ''}</span></div>
    </div>`;
  }

  async function newConfigFromLibrary() {
    state.currentConfig = null;
    try {
      await ensureEditorReady();
      window.MikoRouting.importJSON(JSON.stringify({ version: 1, nodes: [], edges: [] }));
    } catch (e) { toast(e.message, 'error', 5000); return; }
    updateCurrentChip(); await showView('editor');
  }

  async function openConfig(id, skipFetch = false, opts = {}) {
    try {
      const data = skipFetch && state._openedItem ? { item: state._openedItem } : await api(`/api/configs/${id}`);
      const item = data.item;
      await ensureEditorReady();
      window.MikoRouting.importJSON(JSON.stringify(item.graph));
      state.currentConfig = { id: item.id, name: item.name, description: item.description, revision: item.revision, updated_at: item.updated_at };
      updateCurrentChip(); await showView('editor');
      if (!opts.silent) toast(`Конфигурация «${item.name}» открыта в конструкторе.`, 'success', 2600);
    } catch (e) { toast(e.message, 'error', 5000); }
  }

  async function openDemoEditor() {
    state.currentConfig = null;
    try {
      await ensureEditorReady();
      if (typeof window.MikoRouting.loadDemo === 'function') window.MikoRouting.loadDemo();
      else window.MikoRouting.importJSON(JSON.stringify({ version: 1, nodes: [], edges: [] }));
    } catch (e) { toast(e.message, 'error', 5000); return; }
    updateCurrentChip();
    await showView('editor');
  }

  async function openStartSchema() {
    let items = [];
    try {
      const data = await api('/api/configs');
      state.configs = data.items || [];
      state.configUsed = data.used || 0;
      state.configLimit = data.limit || 3;
      items = state.configs;
    } catch (e) {
      toast(`Не удалось загрузить конфигурации: ${e.message}`, 'error', 5000);
    }
    const chosen = items.find((c) => c.is_default) || items[0];
    if (chosen) {
      await openConfig(chosen.id, false, { silent: true });
      return;
    }
    await openDemoEditor();
  }

  async function setDefaultConfig(id, value) {
    try {
      await api(`/api/configs/${id}/default`, { method: 'PUT', body: { is_default: Boolean(value) } });
      toast(value ? 'Конфигурация выбрана по умолчанию.' : 'Отметка «по умолчанию» снята.', 'success', 2400);
    } catch (e) {
      toast(e.message, 'error', 5000);
    }
    await loadConfigsView();
  }

  async function openSaveDialog() {
    const cur = state.currentConfig;
    let graph;
    try { await ensureEditorReady(); graph = window.MikoRouting.getSchema(); }
    catch (e) { toast(e.message, 'error', 5500); return; }
    const body = `<form id="pSaveForm" autocomplete="off">
      <div class="pform-grid"><div class="pfield span-2"><label class="plabel" for="pSaveName">Название конфигурации <small>до 120 символов</small></label><input class="pinput" id="pSaveName" type="text" maxlength="120" required value="${attr(cur?.name || '')}" placeholder="Например, Продажи — рабочее время"></div>
      <div class="pfield span-2"><label class="plabel" for="pSaveDesc">Описание <small>необязательно</small></label><textarea class="ptextarea" id="pSaveDesc" maxlength="1000" rows="3" placeholder="Для какой линии, отдела или сценария эта схема">${esc(cur?.description || '')}</textarea></div></div>
      ${cur ? `<label class="pcheck-row" style="margin-top:13px"><input type="checkbox" id="pSaveAsCopy"><span>Сохранить как новую копию <small style="color:#7886a4">(текущая конфигурация останется без изменений; расходуется ещё одна копия лимита)</small></span></label>` : ''}
      <p class="phint" style="margin-top:11px">В конфигурации сейчас: ${graph.nodes.length} блоков и ${graph.edges.length} связей. Редактор сохраняет схему вместе с проверкой структуры.</p>
      <div class="pform-error" id="pSaveError" hidden></div></form>`;
    const root = openModal({ title: cur ? 'Сохранить конфигурацию' : 'Сохранить новую конфигурацию', subtitle: cur ? `Редактор обновит «${cur.name}» или создаст копию` : 'Схема будет сохранена в вашей библиотеке MIKOcfg', body,
      footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Отмена</button><button class="pbtn pbtn-primary" type="submit" form="pSaveForm" id="pSaveSubmit">${icon('save')} Сохранить</button>` });
    $('#pSaveForm', root).addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = $('#pSaveName').value.trim(); const description = $('#pSaveDesc').value.trim();
      const errEl = $('#pSaveError'); errEl.hidden = true;
      if (!name) { errEl.textContent = 'Укажите название конфигурации.'; errEl.hidden = false; return; }
      const asCopy = cur && $('#pSaveAsCopy')?.checked;
      // Читаем схему в момент сохранения: редактор мог догрузиться, пока окно было открыто.
      try { await ensureEditorReady(); } catch (err) { errEl.textContent = err.message; errEl.hidden = false; return; }
      const graphToSave = window.MikoRouting.getSchema();
      const btn = $('#pSaveSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Сохраняем…';
      try {
        let res;
        if (cur && !asCopy) res = await api(`/api/configs/${cur.id}`, { method: 'PUT', body: { name, description, graph: graphToSave } });
        else res = await api('/api/configs', { method: 'POST', body: { name, description, graph: graphToSave } });
        state.currentConfig = { id: res.item.id, name: res.item.name, description: res.item.description, revision: res.item.revision, updated_at: res.item.updated_at };
        updateCurrentChip(); closeModal(); toast(asCopy ? 'Новая копия конфигурации сохранена.' : 'Конфигурация сохранена.', 'success');
        if (state.view === 'configs') await loadConfigsView();
      } catch (err) { errEl.textContent = err.message; errEl.hidden = false; btn.disabled = false; btn.innerHTML = old; }
    });
  }

  async function downloadConfigJSON(id) {
    try {
      const { item } = await api(`/api/configs/${id}`);
      const blob = new Blob([JSON.stringify(item.graph, null, 2) + '\n'], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob); const a = document.createElement('a');
      a.href = url; a.download = `${String(item.name).replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80) || 'mikocfg'}.json`;
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1500);
      toast('JSON-файл схемы скачан.', 'success', 2400);
    } catch (e) { toast(e.message, 'error', 5000); }
  }

  async function copyConfig(id) {
    try { await api(`/api/configs/${id}/copy`, { method: 'POST', body: {} }); toast('Копия конфигурации создана.', 'success'); await loadConfigsView(); }
    catch (e) { toast(e.message, 'error', 5200); }
  }

  async function deleteConfig(id) {
    const cfg = state.configs.find((c) => c.id === Number(id));
    const yes = await confirmModal({ title: 'Удалить конфигурацию?', text: `Конфигурация «${cfg?.name || '#' + id}» и её история ревизий будут удалены без возможности восстановления.`, confirmLabel: 'Удалить', danger: true });
    if (!yes) return;
    try {
      await api(`/api/configs/${id}`, { method: 'DELETE' });
      if (state.currentConfig?.id === Number(id)) { state.currentConfig = null; updateCurrentChip(); }
      toast('Конфигурация удалена.', 'success'); await loadConfigsView();
    } catch (e) { toast(e.message, 'error', 5000); }
  }

  async function openExchangeModal(id) {
    try {
      const [cfgResp, planResp, serversResp] = await Promise.all([api(`/api/configs/${id}`), api(`/api/configs/${id}/exchange-plan`), api('/api/servers')]);
      const cfg = cfgResp.item, plan = planResp.plan, baseline = planResp.baseline, servers = (serversResp.items || []).filter((s) => s.enabled);
      const stats = plan?.stats || {};
      const warnings = plan?.warnings || [];
      const isAdmin = state.user?.role === 'admin';
      const serverOptions = servers.map((s) => `<option value="${s.id}">${esc(s.name)} — ${esc(s.base_url)}</option>`).join('');
      const applySection = isAdmin
        ? `<div class="psec"><div class="pcard pcard-pad">
          <div class="pcard-head"><div><h4 class="pcard-title">2 · Применить по REST API v3</h4><p class="pcard-sub">Создаёт или обновляет IVR-меню, очереди и входящие маршруты на подключённом сервере MikoPBX. Номера для новых сущностей: ${plan.entry_extension ? `<span class="pcode">${esc(plan.entry_extension)}</span> и далее` : 'от 7500'}.</p></div></div>
          ${servers.length ? `<div class="prow"><div class="pfield" style="flex:1 1 240px"><label class="plabel" for="pApplyServer">Сервер MikoPBX</label><select class="pselect" id="pApplyServer">${serverOptions}</select></div><button class="pbtn pbtn-primary" type="button" id="pApplyBtn" style="align-self:flex-end">${icon('upload')} Применить</button></div><div class="pform-ok" id="pApplyResult" hidden></div><div class="pform-error" id="pApplyError" hidden></div>` : `<div class="pcallout">${icon('info')}<span>Вам пока не назначен ни один сервер MikoPBX. Попросите администратора добавить сервер и выдать доступ в разделе «Администрирование».</span></div>`}
          <p class="phint" style="margin-top:10px">Перед применением MikoPBX проверит API-ключ и права. Очереди создаются без участников — операторов нужно назначить в MikoPBX. Блоки, не имеющие прямого аналога (условия кроме DID, голосовые сообщения, внешние номера, тайм-ауты), перечислены в замечаниях выше.</p>
        </div></div>`
        : `<div class="psec"><div class="pcard pcard-pad"><div class="pcard-head"><div><h4 class="pcard-title">2 · Применение к MikoPBX</h4><p class="pcard-sub">Прямое применение схем через REST API v3 доступно только администратору MIKOcfg.</p></div></div><div class="pcallout">${icon('shield')}<span>Схема сохранена. Скачайте TAR-файл выше и передайте администратору для импорта в MikoPBX. Изменения в живой станции через API вносит только администратор.</span></div></div></div>`;
      const body = `<div class="psec"><div class="pcard pcard-pad">
          <div class="pcard-head"><div><h4 class="pcard-title">1 · Файл импорта для MikoPBX</h4><p class="pcard-sub">Резервная копия в формате MikoPBX: SQL-дамп <span class="pcode">cf/conf/mikopbx.db</span> + <span class="pcode">flist.txt</span>, <span class="pcode">config.json</span>, <span class="pcode">progress.txt</span> внутри TAR.</p></div></div>
          <div class="prow"><span class="pbadge pbadge-ok">${stats.ivr_menus || 0} IVR</span><span class="pbadge pbadge-ok">${stats.call_queues || 0} очередей</span><span class="pbadge ${stats.incoming_routes ? 'pbadge-ok' : 'pbadge-muted'}">${stats.incoming_routes || 0} входящих маршрутов</span><span class="pbadge ${warnings.length ? 'pbadge-warn' : 'pbadge-ok'}">${warnings.length} замечаний</span></div>
          <div class="pcallout" style="margin-top:11px">${icon('alert')}<span><b>Важно:</b> это полноценная резервная копия настроек. Импорт в MikoPBX заменяет базу настроек целиком и перезагружает станцию. Сначала сохраните актуальный бэкап MikoPBX. ${baseline ? `Экспорт будет собран на основе образца <b>«${esc(baseline.name)}»</b>${baseline.is_default ? '' : ''}.` : '<b>Базовый образец MikoPBX ещё не загружен администратором</b> — экспорт файла пока недоступен.'}</span></div>
          ${warnings.length ? `<ul class="pwarn-list">${warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}
          <div class="prow" style="margin-top:13px"><a class="pbtn pbtn-primary ${baseline ? '' : 'pbtn-disabled'}" href="${baseline ? `/api/configs/${cfg.id}/export-mikopbx` : '#'}" ${baseline ? '' : 'aria-disabled="true" onclick="return false"'} id="pExportLink">${icon('download')} Скачать .tar для MikoPBX</a><span class="phint">Импорт: MikoPBX → Резервное копирование → Загрузить резервную копию.</span></div>
        </div></div>
        ${applySection}`;
      const root = openModal({ title: `Обмен с MikoPBX · ${cfg.name}`, subtitle: `${cfg.blocks} блоков, ${cfg.edges} связей. ${isAdmin ? 'Проверьте план и выберите способ переноса.' : 'Проверьте план и скачайте TAR для передачи администратору.'}`, body, footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Закрыть</button>`, wide: true });
      const applyBtn = $('#pApplyBtn', root);
      if (applyBtn) applyBtn.addEventListener('click', async () => {
        const sid = $('#pApplyServer', root).value; const okEl = $('#pApplyResult', root); const errEl = $('#pApplyError', root);
        okEl.hidden = true; errEl.hidden = true; applyBtn.disabled = true; const old = applyBtn.innerHTML; applyBtn.innerHTML = 'Применяем…';
        try {
          const res = await api(`/api/configs/${cfg.id}/apply/${sid}`, { method: 'POST', body: {} });
          const s = res.summary || {};
          okEl.textContent = `Готово: создано ${s.created || 0}, обновлено ${s.updated || 0}${s.failed ? `, ошибок ${s.failed}` : ''}. ${res.message || ''}`;
          if (s.errors?.length) okEl.textContent += ` ${s.errors.map((e) => `${e.kind}: ${e.error}`).join(' | ')}`;
          okEl.hidden = false; toast('Обмен с MikoPBX завершён.', 'success');
        } catch (err) { errEl.textContent = err.message; errEl.hidden = false; }
        applyBtn.disabled = false; applyBtn.innerHTML = old;
      });
    } catch (e) { toast(e.message, 'error', 5000); }
  }

  // ── Серверы MikoPBX и базовый образец ─────────────────────────────────────
  async function loadServersView() {
    const wrap = $('#pv-servers');
    try {
      const reqs = [api('/api/servers')];
      if (state.user?.role === 'admin') reqs.push(api('/api/admin/servers'), api('/api/admin/users'), api('/api/admin/baselines'));
      const res = await Promise.all(reqs);
      state.servers = res[0].items || [];
      if (state.user?.role === 'admin') { state.adminServers = res[1].items || []; state.adminUsers = res[2].items || []; state.baselines = res[3].items || []; }
      renderServersView(wrap);
    } catch (e) { wrap.innerHTML = `<div class="pv-wrap"><div class="pform-error">${esc(e.message)}</div></div>`; }
  }

  function renderServersView(wrap) {
    const admin = state.user?.role === 'admin';
    const userCards = state.servers.length ? state.servers.map((s) => `<article class="pcard pcard-pad">
      <div class="pcard-head"><div style="min-width:0"><h3 class="pcard-title" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${icon('server')} ${esc(s.name)} <span class="pbadge ${s.enabled ? 'pbadge-ok' : 'pbadge-muted'}">${s.enabled ? 'доступен' : 'отключён'}</span></h3><p class="pcard-sub">${esc(s.notes || 'Сервер MikoPBX, назначенный вам администратором')}</p></div><span class="pbadge ${s.has_api_key ? 'pbadge-ok' : 'pbadge-warn'}">${icon('key')} API ${s.has_api_key ? 'настроен' : 'без ключа'}</span></div>
      <div class="pitem-sub" style="margin-bottom:12px">API: <span class="pcode">${esc(s.base_url)}/pbxcore/api/v3</span> · Веб-интерфейс: <span class="pcode">${esc(s.web_url)}</span> · TLS-проверка: ${s.verify_tls ? 'включена' : 'отключена'}</div>
      <div class="prow"><button class="pbtn pbtn-primary pbtn-sm" type="button" data-sact="open-web" data-id="${s.id}" ${s.enabled ? '' : 'disabled'}>${icon('external')} Открыть WEB-интерфейс</button><button class="pbtn pbtn-ghost pbtn-sm" type="button" data-sact="test-user" data-id="${s.id}">${icon('refresh')} Проверить API</button><button class="pbtn pbtn-soft pbtn-sm" type="button" data-sact="pull" data-id="${s.id}" ${s.enabled ? '' : 'disabled'}>${icon('download')} Загрузить из MikoPBX</button></div>
      <p class="phint" style="margin-top:10px">«Открыть WEB-интерфейс» открывает MikoPBX через прокси MIKOcfg — работает, даже если станция за firewall. «Загрузить из MikoPBX» создаст новую конфигурацию в вашей библиотеке по текущим IVR-меню, очередям и входящим маршрутам станции.</p>
    </article>`).join('') : `<div class="pempty"><div class="pempty-icon">${icon('server')}</div><h3>Серверы MikoPBX пока не назначены</h3><p>Администратор MIKOcfg добавляет MikoPBX в локальной сети и выдаёт пользователям доступ по API. После назначения здесь появятся кнопки открытия веб-интерфейса, проверки API и загрузки настроек.</p></div>`;

    let adminHTML = '';
    if (admin) {
      const userNames = new Map(state.adminUsers.map((u) => [u.id, u.full_name || u.username]));
      const serverList = state.adminServers.length ? state.adminServers.map((s) => `<div class="pitem">
          <div class="pitem-main"><span class="pavatar is-lime">${icon('server')}</span><div class="pitem-copy"><div class="pitem-title">${esc(s.name)} <span class="pbadge ${s.enabled ? 'pbadge-ok' : 'pbadge-muted'}">${s.enabled ? 'включён' : 'отключён'}</span>${s.has_api_key ? '<span class="pbadge pbadge-ok">ключ сохранён</span>' : '<span class="pbadge pbadge-warn">нет API-ключа</span>'}</div><div class="pitem-sub">${esc(s.base_url)} → ${esc(s.web_url)}</div><div class="pitem-sub">Доступ: ${s.user_ids?.length ? s.user_ids.map((id) => esc(userNames.get(id) || `#${id}`)).join(', ') : '<span style="color:#7d8aa8">не назначен никому</span>'}</div></div></div>
          <div class="pitem-actions"><button class="pbtn pbtn-ghost pbtn-sm" type="button" data-sact="test-admin" data-id="${s.id}">${icon('refresh')} Тест API</button><button class="pbtn pbtn-ghost pbtn-sm" type="button" data-sact="edit-server" data-id="${s.id}">${icon('edit')} Изменить</button><button class="pbtn pbtn-danger pbtn-sm pbtn-icon" type="button" data-sact="delete-server" data-id="${s.id}" title="Удалить сервер" aria-label="Удалить сервер">${icon('trash')}</button></div>
          ${s.notes ? `<div class="pitem-details">${esc(s.notes)}</div>` : ''}</div>`).join('') : `<div class="pcallout">${icon('info')}<span>Серверы MikoPBX ещё не добавлены. Нажмите «Добавить сервер», укажите адрес, веб-интерфейс и API-ключ, затем отметьте пользователей, которым нужен доступ.</span></div>`;
      const baselines = state.baselines.length ? state.baselines.map((b) => `<div class="pbaseline"><div class="pbaseline-main"><div class="pbaseline-title">${esc(b.name)} ${b.is_default ? '<span class="pbadge pbadge-ok">основной для TAR</span>' : ''}<span class="pbadge pbadge-muted">${b.tables_count || '—'} таблиц</span></div><div class="pbaseline-sub">${esc(b.source_filename || 'файл')} · ${b.routing_counts?.m_IvrMenu ?? 0} IVR, ${b.routing_counts?.m_CallQueues ?? 0} очередей, ${b.routing_counts?.m_IncomingRoutingTable ?? 0} маршрутов · номеров: ${b.extensions_count ?? 0} · загружен ${esc(fmtDate(b.created_at))}</div></div><div class="pitem-actions"><button class="pbtn pbtn-soft pbtn-sm" type="button" data-sact="open-baseline" data-id="${b.id}" title="Создать новую конфигурацию из образца и открыть её в конструкторе">${icon('layout')} Открыть в конструкторе</button>${b.is_default ? '' : `<button class="pbtn pbtn-ghost pbtn-sm" type="button" data-sact="default-baseline" data-id="${b.id}">Сделать основным</button>`}<button class="pbtn pbtn-danger pbtn-sm pbtn-icon" type="button" data-sact="delete-baseline" data-id="${b.id}" title="Удалить образец" aria-label="Удалить образец">${icon('trash')}</button></div></div>`).join('') : `<div class="pcallout">${icon('info')}<span>Загрузите резервную копию MikoPBX — она станет образцом для открытия схемы в конструкторе и генерации файлов импорта. Подойдёт TAR-архив резервной копии (например, <span class="pcode">backup_*.tar</span>), ZIP, SQL-дамп или <span class="pcode">mikopbx.db</span>.</span></div>`;
      adminHTML = `<div class="psec"><div class="psec-head"><div><h2 class="psec-title">${icon('server')} Серверы MikoPBX</h2><p class="psec-sub">Полные параметры подключения к WEB-интерфейсу и API. Пользователи видят только назначенные им серверы и не получают API-ключ.</p></div><button class="pbtn pbtn-primary" type="button" data-sact="add-server">${icon('plus')} Добавить сервер</button></div><div class="plist">${serverList}</div></div>
        <div class="psec"><div class="psec-head"><div><h2 class="psec-title">${icon('file')} Образцы MikoPBX: схема и импорт</h2><p class="psec-sub">Образец — это резервная копия станции. Из него можно открыть редактируемую схему (IVR, очереди, входящие маршруты) и применить её через API, либо использовать как шаблон для TAR-файла полного импорта. Основной образец подставляется в экспорт по умолчанию.</p></div></div>
          <div class="plist" style="margin-bottom:11px">${baselines}</div>
          <form class="pupload" id="pBaselineForm" autocomplete="off"><div class="pfield"><label class="plabel" for="pBaselineName">Название образца</label><input class="pinput" id="pBaselineName" type="text" maxlength="120" placeholder="Например, MikoPBX продаж — декабрь 2026"></div><div class="pfield"><label class="plabel" for="pBaselineFile">Файл резервной копии <small>tar / zip / sql / db, до 130 МБ</small></label><input id="pBaselineFile" type="file" accept=".tar,.gz,.tgz,.zip,.sql,.db,.backup" required></div><button class="pbtn pbtn-soft" type="submit" id="pBaselineUploadBtn">${icon('upload')} Загрузить образец</button></form>
          <p class="phint" style="margin-top:8px">Загрузка и разбор выполняются сразу. Образец хранится в БД MIKOcfg; кнопка «Открыть в конструкторе» создаст из него новую конфигурацию. Для полного переноса настроек используйте экспорт TAR.</p></div>`;
    }
    wrap.innerHTML = `<div class="pv-wrap"><div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Обмен настройками</p><h1 class="pv-title">MikoPBX</h1><p class="pv-sub">Ваши подключения к MikoPBX и обмен настройками. Администратор выдаёт доступ к серверам в локальной сети; API-ключи хранятся в зашифрованном виде и не показываются пользователям.</p></div><div class="pv-actions"><button class="pbtn pbtn-ghost" type="button" data-sact="refresh-view">${icon('refresh')} Обновить</button></div></div>
      <div class="psec"><div class="psec-head"><div><h2 class="psec-title">${icon('server')} Доступные серверы MikoPBX</h2><p class="psec-sub">${state.servers.length ? 'Нажмите на карточке «Проверить API» или «Загрузить из MikoPBX».' : 'Список появится, когда администратор назначит вам сервер.'}</p></div></div><div class="plist">${userCards}</div></div>
      ${adminHTML}</div>`;
    const form = $('#pBaselineForm', wrap);
    if (form) form.addEventListener('submit', async (ev) => { ev.preventDefault(); await uploadBaseline(form); });
    const testBtn = $('#pApplyBtn'); // no-op
  }

  async function uploadBaseline(form) {
    const file = $('#pBaselineFile', form).files?.[0]; const name = $('#pBaselineName', form).value.trim() || 'Образец MikoPBX';
    if (!file) { toast('Выберите файл резервной копии MikoPBX.', 'error'); return; }
    const btn = $('#pBaselineUploadBtn', form); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Загружаем и разбираем…';
    try {
      const headers = { 'X-CSRF-Token': state.csrf, 'X-Baseline-Name': encodeURIComponent(name), 'X-Filename': encodeURIComponent(file.name), 'X-Set-Default': '1', 'Content-Type': 'application/octet-stream' };
      const resp = await fetch('/api/admin/baselines', { method: 'POST', credentials: 'same-origin', headers, body: file });
      let data = null; try { data = await resp.json(); } catch (_) {}
      if (!resp.ok) throw new Error(data?.error || `Ошибка загрузки (${resp.status})`);
      toast(`Образец «${data.item.name}» загружен: ${data.item.tables_count} таблиц, ${data.item.extensions_count} внутренних номеров.`, 'success', 4500);
      await loadServersView();
    } catch (e) { toast(e.message, 'error', 5500); btn.disabled = false; btn.innerHTML = old; }
  }

  function openWebInterface(id) {
    const server = state.servers.find((s) => s.id === Number(id)) || state.adminServers.find((s) => s.id === Number(id));
    const name = server?.name || `#${id}`;
    const url = `/mikopbx-web/${Number(id)}/`;
    return openModal({
      title: `Веб-интерфейс MikoPBX · ${name}`,
      subtitle: 'Страница открыта через прокси MIKOcfg — так она доступна, даже если станция находится за firewall. MikoPBX может периодически обновлять данные; закройте окно после работы.',
      body: `<div class="pweb-wrap"><iframe id="pMikoWebFrame" class="pweb-frame" src="${url}" title="Веб-интерфейс MikoPBX" allow="clipboard-read; clipboard-write"></iframe></div>`,
      footer: `<div class="left"><span class="phint">Прямой адрес станции: <span class="pcode">${esc(server?.web_url || '')}</span>. Если он недоступен из вашей сети, используйте это окно.</span></div><a class="pbtn pbtn-ghost" href="${url}" target="_blank" rel="noopener noreferrer">Открыть в новой вкладке</a><button class="pbtn pbtn-primary" type="button" data-pclose>Закрыть</button>`,
      web: true
    });
  }

  async function openServerModal(server = null) {
    try {
      const users = state.adminUsers.length ? state.adminUsers : (await api('/api/admin/users')).items || [];
      state.adminUsers = users;
      const assigned = new Set(server?.user_ids || []);
      const userChoices = users.map((u) => `<label class="pchoice"><input type="checkbox" name="pServerUsers" value="${u.id}" ${assigned.has(u.id) ? 'checked' : ''}><span><strong>${esc(u.full_name || u.username)}</strong><small>${esc(u.username)} · ${esc(u.email)}</small></span></label>`).join('');
      const body = `<form id="pServerForm" autocomplete="off"><div class="pform-grid">
        <div class="pfield span-2"><label class="plabel" for="pSrvName">Название сервера</label><input class="pinput" id="pSrvName" type="text" maxlength="120" required value="${attr(server?.name || '')}" placeholder="Например, MikoPBX офис"></div>
        <div class="pfield"><label class="plabel" for="pSrvBase">Адрес MikoPBX / API <small>https://host</small></label><input class="pinput" id="pSrvBase" type="text" required value="${attr(server?.base_url || '')}" placeholder="https://192.168.0.210"></div>
        <div class="pfield"><label class="plabel" for="pSrvWeb">Веб-интерфейс <small>если отличается</small></label><input class="pinput" id="pSrvWeb" type="text" value="${attr(server?.web_url || '')}" placeholder="https://192.168.0.210"></div>
        <div class="pfield span-2"><label class="plabel" for="pSrvKey">API-ключ MikoPBX <small>${server ? (server.has_api_key ? 'сохранён — оставьте пустым, чтобы не менять' : 'не задан') : 'обязательно при создании'}</small></label><input class="pinput" id="pSrvKey" type="password" autocomplete="new-password" placeholder="${server?.has_api_key ? '•••••••••••••••• (не менять)' : 'Вставьте API-ключ из MikoPBX'}"></div>
        <div class="pfield span-2"><label class="plabel" for="pSrvNotes">Заметка для администратора</label><textarea class="ptextarea" id="pSrvNotes" maxlength="1000" rows="2" placeholder="Расположение, ответственный, особенности подключения">${esc(server?.notes || '')}</textarea></div>
        <label class="pcheck-row"><input type="checkbox" id="pSrvEnabled" ${server ? (server.enabled ? 'checked' : '') : 'checked'}><span>Сервер включён и доступен пользователям</span></label>
        <label class="pcheck-row"><input type="checkbox" id="pSrvVerify" ${server ? (server.verify_tls ? 'checked' : '') : 'checked'}><span>Проверять TLS-сертификат MikoPBX</span></label>
        <div class="pfield span-2"><label class="plabel">Кому выдать доступ по API <small>API-ключ останется скрытым</small></label><div class="pchoice-list">${userChoices || '<div class="phint">Пользователи ещё не созданы.</div>'}</div></div></div>
        <p class="phint" style="margin-top:10px">API-ключ создаётся в MikoPBX: Система → API-ключи. Для обмена нужны права на IVR-меню, очереди звонков и входящие маршруты. Ключ шифруется на сервере MIKOcfg.</p><div class="pform-error" id="pServerError" hidden></div></form>`;
      const root = openModal({ title: server ? 'Изменить сервер MikoPBX' : 'Новый сервер MikoPBX', subtitle: 'Полные настройки подключения и доступ пользователей', body, wide: true,
        footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Отмена</button><button class="pbtn pbtn-primary" type="submit" form="pServerForm" id="pServerSubmit">${icon('save')} Сохранить сервер</button>` });
      $('#pServerForm', root).addEventListener('submit', async (e) => {
        e.preventDefault();
        const payload = {
          name: $('#pSrvName').value.trim(), base_url: $('#pSrvBase').value.trim(), web_url: $('#pSrvWeb').value.trim(),
          verify_tls: $('#pSrvVerify').checked, enabled: $('#pSrvEnabled').checked, notes: $('#pSrvNotes').value.trim(),
          user_ids: $$('input[name="pServerUsers"]:checked', root).map((i) => Number(i.value)),
        };
        const key = $('#pSrvKey').value.trim(); if (key) payload.api_key = key;
        const err = $('#pServerError'); err.hidden = true; const btn = $('#pServerSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Сохраняем…';
        try {
          if (server) await api(`/api/admin/servers/${server.id}`, { method: 'PUT', body: payload });
          else await api('/api/admin/servers', { method: 'POST', body: payload });
          closeModal(); toast(server ? 'Сервер MikoPBX обновлён.' : 'Сервер MikoPBX добавлен.', 'success'); await loadServersView();
        } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.innerHTML = old; }
      });
    } catch (e) { toast(e.message, 'error', 5000); }
  }

  async function onServersClick(e) {
    const btn = e.target.closest('[data-sact]'); if (!btn) return;
    const act = btn.dataset.sact, id = btn.dataset.id;
    if (act === 'refresh-view') return loadServersView();
    if (act === 'open-web') return openWebInterface(id);
    if (act === 'add-server') return openServerModal(null);
    if (act === 'edit-server') return openServerModal(state.adminServers.find((s) => s.id === Number(id)));
    if (act === 'open-baseline') {
      const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = 'Разбираем образец…';
      try {
        const res = await api(`/api/admin/baselines/${id}/open`, { method: 'POST', body: {} });
        toast(`Из образца создана конфигурация: ${res.info.nodes} ${pluralRu(res.info.nodes, ['блок', 'блока', 'блоков'])}, ${res.info.edges} ${pluralRu(res.info.edges, ['связь', 'связи', 'связей'])}.`, 'success', 4500);
        state.currentConfig = null; await openConfig(res.item.id);
        if (state.view !== 'editor') { btn.disabled = false; btn.innerHTML = old; }
      } catch (ex) { toast(ex.message, 'error', 6500); btn.disabled = false; btn.innerHTML = old; }
      return;
    }
    if (act === 'delete-server') {
      const s = state.adminServers.find((x) => x.id === Number(id));
      const yes = await confirmModal({ title: 'Удалить сервер MikoPBX?', text: `Сервер «${s?.name || '#' + id}» будет удалён, доступ пользователей к нему прекратится. Сохранённые конфигурации не пострадают.`, confirmLabel: 'Удалить сервер', danger: true }); if (!yes) return;
      try { await api(`/api/admin/servers/${id}`, { method: 'DELETE' }); toast('Сервер удалён.', 'success'); await loadServersView(); } catch (ex) { toast(ex.message, 'error'); } return;
    }
    if (act === 'default-baseline') {
      try { await api(`/api/admin/baselines/${id}/default`, { method: 'PUT', body: {} }); toast('Основной образец изменён.', 'success'); await loadServersView(); } catch (ex) { toast(ex.message, 'error'); } return;
    }
    if (act === 'delete-baseline') {
      const b = state.baselines.find((x) => x.id === Number(id));
      const yes = await confirmModal({ title: 'Удалить образец импорта?', text: `Образец «${b?.name || '#' + id}» будет удалён. Уже созданные конфигурации останутся, но экспорт файла MikoPBX потребует другого образца.`, confirmLabel: 'Удалить образец', danger: true }); if (!yes) return;
      try { await api(`/api/admin/baselines/${id}`, { method: 'DELETE' }); toast('Образец удалён.', 'success'); await loadServersView(); } catch (ex) { toast(ex.message, 'error'); } return;
    }
    const isAdminTest = act === 'test-admin';
    const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = 'Проверяем…';
    try {
      if (act === 'test-user' || isAdminTest) {
        const res = await api(`/api/${isAdminTest ? 'admin/' : ''}servers/${id}/test`, { method: 'POST', body: {} });
        if (res.ok) toast(`MikoPBX доступен: ${res.result.latency_ms} мс, ${res.result.endpoint}`, 'success', 4200);
        else toast(`MikoPBX не ответил: ${res.result.error || 'неизвестная ошибка'}`, 'error', 5500);
      } else if (act === 'pull') {
        btn.innerHTML = 'Загружаем…';
        const res = await api(`/api/servers/${id}/pull`, { method: 'POST', body: {} });
        toast(`Из MikoPBX импортировано: ${res.info.ivr_menus} IVR, ${res.info.call_queues} очередей, ${res.info.edges} связей.`, 'success', 4200);
        state.currentConfig = null; await openConfig(res.item.id);
        return;
      }
    } catch (ex) { toast(ex.message, 'error', 6000); }
    btn.disabled = false; btn.innerHTML = old;
  }

  // ── Журнал звонков и записи ───────────────────────────────────────────────
  function callDateISO(d) {
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function callParseDate(value) {
    const parts = String(value || '').split('-').map(Number);
    return new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1);
  }

  function callShiftDate(value, days) {
    const d = callParseDate(value); d.setDate(d.getDate() + days); return callDateISO(d);
  }

  function fmtIsoDate(value) {
    const m = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return m ? `${m[3]}.${m[2]}.${m[1]}` : '—';
  }

  function fmtCallStamp(value) {
    const m = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/);
    if (!m) return value ? String(value) : '—';
    return `${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}${m[6] ? `:${m[6]}` : ''}`;
  }

  function fmtCallDate(value) {
    const m = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? `${m[3]}.${m[2]}.${m[1]}` : '—';
  }

  function fmtCallTime(value) {
    const m = String(value || '').match(/[ T](\d{2}:\d{2}(?::\d{2})?)/);
    return m ? m[1] : '—';
  }

  function fmtClock(seconds) {
    let s = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(s / 3600); s %= 3600;
    const m = Math.floor(s / 60); const sec = s % 60;
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
  }

  function pluralRu(n, forms) {
    const abs = Math.abs(Number(n) || 0) % 100;
    const last = abs % 10;
    if (abs > 10 && abs < 20) return forms[2];
    if (last > 1 && last < 5) return forms[1];
    if (last === 1) return forms[0];
    return forms[2];
  }

  function callStatus(value) {
    const raw = String(value || '').trim().toUpperCase();
    if (raw === 'ANSWERED') return { label: 'Отвечен', cls: 'pbadge-ok' };
    if (raw === 'NOANSWER' || raw === 'NO ANSWER') return { label: 'Не отвечен', cls: 'pbadge-warn' };
    if (raw === 'BUSY') return { label: 'Занято', cls: 'pbadge-warn' };
    if (raw === 'FAILED') return { label: 'Ошибка', cls: 'pbadge-danger' };
    if (raw === 'CANCEL') return { label: 'Отменён', cls: 'pbadge-muted' };
    return { label: value ? String(value) : 'Неизвестно', cls: 'pbadge-muted' };
  }

  function callMissedBreakdown(summary) {
    const counts = summary?.by_disposition || {};
    const order = ['NOANSWER', 'NO ANSWER', 'BUSY', 'FAILED'];
    const extra = Object.keys(counts).filter((key) => key !== 'ANSWERED' && !order.includes(key));
    return [...order, ...extra].map((key) => {
      const count = Number(counts[key] || 0);
      return count ? `${callStatus(key).label} ${count}` : '';
    }).filter(Boolean).join(' · ');
  }

  function defaultCallFilters() {
    const to = callDateISO(new Date());
    return {
      dateFrom: callShiftDate(to, -6), dateTo: to, src_num: '', dst_num: '', did: '', disposition: '',
      search: '', limit: 50, offset: 0, sort: 'start', order: 'desc', grouped: true,
    };
  }

  function callRangeDates(range) {
    const today = callDateISO(new Date());
    if (range === 'today') return [today, today];
    if (range === 'yesterday') { const y = callShiftDate(today, -1); return [y, y]; }
    if (range === '7') return [callShiftDate(today, -6), today];
    if (range === '30') return [callShiftDate(today, -29), today];
    if (range === 'month') { const d = new Date(); d.setDate(1); return [callDateISO(d), today]; }
    return [callShiftDate(today, -6), today];
  }

  function callReportRangeDates(period) {
    const today = callDateISO(new Date());
    if (period === 'day') return [today, today];
    if (period === 'week') return [callShiftDate(today, -6), today];
    if (period === 'month') return [callShiftDate(today, -29), today];
    if (period === 'year') return [callShiftDate(today, -364), today];
    return [today, today];
  }

  function callQuery(filters, serverId, withSummary) {
    const p = new URLSearchParams();
    p.set('server_id', String(serverId));
    p.set('grouped', '1'); p.set('dateFrom', filters.dateFrom); p.set('dateTo', filters.dateTo);
    for (const key of ['src_num', 'dst_num', 'did', 'disposition', 'search']) {
      if (filters[key]) p.set(key, filters[key]);
    }
    p.set('limit', String(filters.limit || 50)); p.set('offset', String(filters.offset || 0));
    p.set('sort', filters.sort || 'start'); p.set('order', filters.order || 'desc');
    if (withSummary) p.set('summary', '1');
    return '/api/calls?' + p.toString();
  }

  function readCallFilters() {
    const cv = state.callView;
    const form = $('#pCallsFilter');
    if (!form) return { ...(cv.filters || defaultCallFilters()), offset: 0 };
    const sortRaw = $('#pCallsSort')?.value || 'start|desc';
    const [sort, order] = sortRaw.split('|');
    return {
      dateFrom: $('#pCallsFrom')?.value || '',
      dateTo: $('#pCallsTo')?.value || '',
      src_num: $('#pCallsSrc')?.value.trim() || '',
      dst_num: $('#pCallsDst')?.value.trim() || '',
      did: $('#pCallsDid')?.value.trim() || '',
      disposition: $('#pCallsDisp')?.value || '',
      search: $('#pCallsSearch')?.value.trim() || '',
      limit: Number($('#pCallsLimit')?.value || 50),
      offset: 0, sort: sort || 'start', order: order || 'desc', grouped: true,
    };
  }

  function validateCallFilters(filters) {
    if (!filters.dateFrom || !filters.dateTo) return 'Укажите обе даты периода — «с» и «по».';
    if (filters.dateFrom > filters.dateTo) return 'Дата «с» не может быть позже даты «по».';
    const days = Math.round((callParseDate(filters.dateTo) - callParseDate(filters.dateFrom)) / 86400000) + 1;
    if (!Number.isFinite(days) || days < 1) return 'Некорректный период.';
    if (days > 365) return 'Период не должен превышать 365 дней.';
    if (filters.search.length > 255) return 'Строка поиска длиннее 255 символов.';
    return '';
  }

  async function loadCallsView() {
    const cv = state.callView;
    if (!cv.filters) cv.filters = defaultCallFilters();
    cv.loading = true; cv.error = ''; cv.requestSeq += 1;
    renderCallsView();
    try {
      const data = await api('/api/servers');
      cv.servers = (data.items || []).filter((s) => s.assigned !== false && s.enabled !== false);
      if (!cv.servers.length) {
        cv.serverId = null; cv.items = []; cv.pagination = null; cv.summary = null;
        cv.report = { enabled: false, smtp_ready: false, available: false, recipient: '' };
        cv.loading = false; renderCallsView(); return;
      }
      if (!cv.servers.some((s) => s.id === cv.serverId)) {
        cv.serverId = cv.servers[0].id; cv.filters = defaultCallFilters();
      }
      await loadCallsData(true);
    } catch (e) {
      cv.error = `Не удалось получить список серверов MikoPBX: ${e.message}`;
      cv.loading = false; cv.servers = []; cv.serverId = null; cv.items = []; cv.pagination = null; cv.summary = null;
      cv.report = { enabled: false, smtp_ready: false, available: false, recipient: '' };
      renderCallsView();
    }
  }

  async function loadCallsData(withSummary) {
    const cv = state.callView;
    if (!cv.serverId || !cv.filters) return;
    const seq = ++cv.requestSeq;
    cv.loading = true; cv.error = '';
    if (withSummary) { cv.summary = null; cv.summaryError = ''; }
    renderCallsView();
    try {
      const res = await api(callQuery(cv.filters, cv.serverId, withSummary));
      if (seq !== cv.requestSeq) return;
      cv.items = res.items || []; cv.pagination = res.pagination || null;
      if (res.report) cv.report = res.report;
      if (withSummary) { cv.summary = res.summary || null; cv.summaryError = res.summary_error || ''; }
      else if (res.summary) cv.summary = res.summary;
    } catch (e) {
      if (seq !== cv.requestSeq) return;
      cv.items = []; cv.pagination = null; cv.error = e.message;
      if (withSummary) { cv.summary = null; cv.summaryError = ''; }
    } finally {
      if (seq === cv.requestSeq) {
        cv.loading = false;
        if (state.view === 'calls') renderCallsView();
      }
    }
  }

  function callPartyHTML(name, number) {
    const title = String(name || '').trim() || String(number || '').trim() || '—';
    const sub = number && number !== title ? String(number) : '';
    return `<div class="pcalls-party"><strong>${esc(title)}</strong>${sub ? `<span>${esc(sub)}</span>` : ''}</div>`;
  }

  function callServerOptionsHTML(cv) {
    return cv.servers.map((s) => `<option value="${s.id}" ${s.id === cv.serverId ? 'selected' : ''}>${esc(s.name)}${s.enabled ? '' : ' (отключён)'}</option>`).join('');
  }

  function callFiltersHTML(cv) {
    const f = cv.filters || defaultCallFilters();
    const report = cv.report || {};
    const reportReady = Boolean(report.available && report.recipient);
    const reportTitle = reportReady
      ? 'Отправить отчёт на email из профиля'
      : report.enabled
        ? (report.smtp_ready ? 'Укажите корректный email в профиле пользователя' : 'Почтовый сервер не настроен администратором')
        : 'Администратор не включил отчёты о звонках на email';
    const sortValue = `${f.sort || 'start'}|${f.order || 'desc'}`;
    const sortOptions = [['start|desc', 'Сначала новые'], ['start|asc', 'Сначала старые']].map(([value, label]) => `<option value="${value}" ${sortValue === value ? 'selected' : ''}>${label}</option>`).join('');
    const limitOptions = [25, 50, 100, 200].map((n) => `<option value="${n}" ${Number(f.limit) === n ? 'selected' : ''}>${n}</option>`).join('');
    const dispOptions = [['', 'Все статусы'], ['ANSWERED', 'Отвечен'], ['NOANSWER', 'Не отвечен'], ['BUSY', 'Занято'], ['FAILED', 'Ошибка'], ['CANCEL', 'Отменён']].map(([value, label]) => `<option value="${value}" ${String(f.disposition || '') === value ? 'selected' : ''}>${label}</option>`).join('');
    return `<form class="pcard pcalls-form" id="pCallsFilter" autocomplete="off">
      <div class="pcalls-form-head">
        <div class="pfield">
          <label class="plabel" for="pCallsServer">Сервер MikoPBX <small>журнал CDR станции</small></label>
          <select class="pselect" id="pCallsServer">${callServerOptionsHTML(cv)}</select>
        </div>
        <div class="pcalls-presets">
          <span class="pcalls-presets-label">Быстрый период</span>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="range" data-range="today">Сегодня</button>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="range" data-range="yesterday">Вчера</button>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="range" data-range="7">7 дней</button>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="range" data-range="30">30 дней</button>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="range" data-range="month">Этот месяц</button>
        </div>
      </div>
      <div class="pcalls-grid">
        <div class="pfield"><label class="plabel" for="pCallsFrom">Дата с</label><input class="pinput" id="pCallsFrom" type="date" value="${attr(f.dateFrom)}" required></div>
        <div class="pfield"><label class="plabel" for="pCallsTo">Дата по <small>включительно</small></label><input class="pinput" id="pCallsTo" type="date" value="${attr(f.dateTo)}" required></div>
        <div class="pfield"><label class="plabel" for="pCallsSrc">Откуда <small>номер или имя</small></label><input class="pinput" id="pCallsSrc" type="text" maxlength="64" value="${attr(f.src_num)}" placeholder="+7 906… или Иванов"></div>
        <div class="pfield"><label class="plabel" for="pCallsDst">Куда <small>номер, имя или DID</small></label><input class="pinput" id="pCallsDst" type="text" maxlength="64" value="${attr(f.dst_num)}" placeholder="101, 8800, voicemail"></div>
        <div class="pfield"><label class="plabel" for="pCallsDid">DID</label><input class="pinput" id="pCallsDid" type="text" maxlength="64" value="${attr(f.did)}" placeholder="Внешний номер станции"></div>
        <div class="pfield"><label class="plabel" for="pCallsDisp">Статус</label><select class="pselect" id="pCallsDisp">${dispOptions}</select></div>
        <div class="pfield span-2"><label class="plabel" for="pCallsSearch">Поиск <small>номер, имя сотрудника или DID</small></label><input class="pinput" id="pCallsSearch" type="search" maxlength="255" value="${attr(f.search)}" placeholder="Например, 9066602928 или админ"></div>
        <div class="pfield"><label class="plabel" for="pCallsLimit">Показывать <small>записей</small></label><select class="pselect" id="pCallsLimit">${limitOptions}</select></div>
        <div class="pfield"><label class="plabel" for="pCallsSort">Сортировка</label><select class="pselect" id="pCallsSort">${sortOptions}</select></div>
      </div>
      <div class="pcalls-filter-actions">
        <button class="pbtn pbtn-primary" type="submit" id="pCallsApply">${icon('sliders')} Показать</button>
        <button class="pbtn pbtn-soft" type="button" data-call-act="report" ${reportReady ? '' : 'disabled'} title="${attr(reportTitle)}">${icon('mail')} Отчёт на email</button>
        <button class="pbtn pbtn-ghost" type="button" data-call-act="reset">${icon('refresh')} Сбросить</button>
        <span class="pcalls-filter-hint">${icon('info')} Время — как на станции. Период включительно; до 365 дней.</span>
      </div>
    </form>`;
  }

  function callSummaryHTML(cv) {
    const summary = cv.summary;
    if (!summary) return cv.loading ? `<div class="pcard pcard-pad pcalls-summary-loading">${icon('refresh')} Считаем сводку по звонкам…</div>` : '';
    const coverage = summary.coverage || {};
    const approx = coverage.truncated ? '≈' : '';
    const answeredPct = summary.scanned ? Math.round((Number(summary.answered || 0) / Number(summary.scanned)) * 100) : 0;
    const breakdown = callMissedBreakdown(summary);
    return `<div class="pstats pcalls-stats">
        <div class="pstat is-lime"><strong>${Number(summary.total || 0)}</strong><span>${pluralRu(summary.total, ['звонок', 'звонка', 'звонков'])} · источников: ${Number(summary.unique_sources || 0)}</span></div>
        <div class="pstat"><strong>${approx}${Number(summary.answered || 0)}</strong><span>отвечено${summary.scanned ? ` · ${answeredPct}%` : ''}</span></div>
        <div class="pstat"><strong>${approx}${Number(summary.unanswered || 0)}</strong><span>без ответа${breakdown ? ` · ${esc(breakdown)}` : ''}</span></div>
        <div class="pstat is-aqua"><strong>${approx}${fmtClock(summary.total_billsec)}</strong><span>время разговоров${summary.answered ? ` · среднее ${fmtClock(summary.avg_billsec)}` : ''}</span></div>
      </div>
      ${coverage.truncated ? `<div class="pcallout pcalls-note">${icon('info')}<span>Сводка рассчитана по первым ${Number(summary.scanned || 0)} из ${Number(summary.total || 0)} звонков. Чтобы получить точные цифры по всей выборке, сузьте период или фильтры.</span></div>` : ''}
      ${cv.summaryError ? `<div class="pform-error">Сводка недоступна: ${esc(cv.summaryError)}</div>` : ''}`;
  }

  function callsTableHTML(cv) {
    if (cv.loading) return `<div class="pcalls-loading">${icon('refresh')} Загружаем звонки из MikoPBX…</div>`;
    if (cv.error) return `<div class="pform-error" style="margin:16px">${esc(cv.error)}</div>`;
    if (!cv.items.length) return `<div class="pempty pcalls-empty"><div class="pempty-icon">${icon('phone')}</div><h3>Звонки не найдены</h3><p>Измените период или фильтры. Проверьте, что в MikoPBX ведётся журнал звонков и у API-ключа есть доступ к CDR и записям.</p></div>`;
    const rows = cv.items.map((group, index) => {
      const status = callStatus(group.disposition);
      const legs = Array.isArray(group.records) ? group.records : [];
      const recCount = Number(group.recording_count != null ? group.recording_count : (group.has_recording ? 1 : 0));
      const duration = group.totalDuration != null ? group.totalDuration : group.duration;
      const billsec = group.totalBillsec != null ? group.totalBillsec : group.billsec;
      const recording = recCount
        ? `<span class="pbadge pbadge-ok">${icon('play')} ${recCount} ${pluralRu(recCount, ['запись', 'записи', 'записей'])}</span>`
        : '<span class="pbadge pbadge-muted">нет</span>';
      const action = recCount
        ? `<button class="pbtn pbtn-soft pbtn-sm" type="button" data-call-act="open" data-index="${index}">${icon('play')} Слушать</button>`
        : `<button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="open" data-index="${index}">${icon('info')} Детали</button>`;
      return `<tr data-calls-row="${index}">
        <td><div class="pcalls-time">${esc(fmtCallDate(group.start))}</div><div class="pcalls-time-sub">${esc(fmtCallTime(group.start))}</div></td>
        <td>${callPartyHTML(group.src_name, group.src_num)}</td>
        <td>${callPartyHTML(group.dst_name, group.dst_num)}</td>
        <td>${group.did ? `<span class="pcode">${esc(group.did)}</span>` : '—'}</td>
        <td><span class="pbadge ${status.cls}">${esc(status.label)}</span>${legs.length > 1 ? `<div class="pcalls-legs-count">${legs.length} ${pluralRu(legs.length, ['плечо', 'плеча', 'плеч'])}</div>` : ''}</td>
        <td class="pcalls-num">${fmtClock(duration)}</td>
        <td class="pcalls-num">${fmtClock(billsec)}</td>
        <td>${recording}</td>
        <td class="pcalls-row-action">${action}</td>
      </tr>`;
    }).join('');
    return `<div class="pcalls-table-scroll">
      <table class="pcalls-table" aria-label="Журнал звонков MikoPBX">
        <thead><tr><th>Время</th><th>Откуда</th><th>Куда</th><th>DID</th><th>Статус</th><th>Длительность</th><th>Разговор</th><th>Запись</th><th aria-label="Действие"></th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
  }

  function renderCallsView() {
    const wrap = $('#pv-calls'); if (!wrap) return;
    const cv = state.callView;
    const isAdmin = state.user?.role === 'admin';
    const head = `<div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Журнал MikoPBX</p><h1 class="pv-title">Звонки</h1><p class="pv-sub">Кто звонил, когда и откуда — журнал CDR выбранной станции. Фильтруйте по периоду, источнику, назначению, DID, статусу и поиску, слушайте записи и скачивайте их через защищённый прокси MIKOcfg.</p></div><div class="pv-actions"><button class="pbtn pbtn-ghost" type="button" data-call-act="refresh">${icon('refresh')} Обновить</button></div></div>`;
    if (!cv.servers.length) {
      let body = '';
      if (cv.loading) body = `<div class="pcard pcard-pad pcalls-loading">${icon('refresh')} Получаем список доступных серверов MikoPBX…</div>`;
      else if (cv.error) body = `<div class="pform-error">${esc(cv.error)}</div><div class="prow" style="margin-top:12px"><button class="pbtn pbtn-primary" type="button" data-call-act="reload-servers">${icon('refresh')} Повторить</button><button class="pbtn pbtn-ghost" type="button" data-call-act="go-servers">${icon('server')} Открыть MikoPBX</button></div>`;
      else body = `<div class="pempty"><div class="pempty-icon">${icon('phone')}</div><h3>${isAdmin ? 'MikoPBX не подключена к вашей учётной записи' : 'Нет доступных серверов MikoPBX'}</h3><p>${isAdmin ? 'Журнал звонков пуст, пока MikoPBX не подключена. Откройте раздел MikoPBX → «Серверы MikoPBX» → «Изменить» и отметьте себя в списке доступа.' : 'Администратор MIKOcfg назначает пользователю серверы, по которым можно смотреть журнал звонков и слушать записи. После назначения вернитесь на эту вкладку.'}</p><button class="pbtn pbtn-primary" type="button" data-call-act="go-servers">${isAdmin ? `${icon('plus')} Подключить MikoPBX` : `${icon('server')} Перейти к MikoPBX`}</button></div>`;
      wrap.innerHTML = `<div class="pv-wrap">${head}${body}</div>`;
      return;
    }
    const f = cv.filters || defaultCallFilters();
    const p = cv.pagination;
    const total = p ? Number(p.total || 0) : 0;
    const offset = p ? Number(p.offset || 0) : 0;
    const limit = p ? Number(p.limit || f.limit || 50) : Number(f.limit || 50);
    const from = total ? offset + 1 : 0;
    const to = p ? Math.min(offset + limit, total) : 0;
    const pager = p && total > 0 ? `<div class="pcalls-pager">
      <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="prev" ${offset <= 0 ? 'disabled' : ''}>${icon('arrow')} Назад</button>
      <span class="pcalls-pager-info">Показано ${from}–${to} из ${total} · страница ${Math.floor(offset / limit) + 1}</span>
      <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="next" ${p.hasMore ? '' : 'disabled'}>Вперёд ${icon('arrow')}</button>
    </div>` : '';
    wrap.innerHTML = `<div class="pv-wrap">${head}
      ${callFiltersHTML(cv)}
      ${callSummaryHTML(cv)}
      <div class="pcard pcalls-table-card">
        <div class="pcalls-table-head">
          <div><h2 class="psec-title">${icon('phone')} Журнал звонков</h2><p class="psec-sub">Период: ${esc(fmtIsoDate(f.dateFrom))} — ${esc(fmtIsoDate(f.dateTo))}${p ? ` · найдено ${total} ${pluralRu(total, ['звонок', 'звонка', 'звонков'])}` : ''}.</p></div>
          <button class="pbtn pbtn-ghost pbtn-sm" type="button" data-call-act="export" ${cv.items.length && !cv.loading ? '' : 'disabled'} title="Скачать текущую страницу журнала в CSV">${icon('download')} CSV страницы</button>
        </div>
        ${callsTableHTML(cv)}
        ${pager}
      </div>
    </div>`;
  }

  function openCallDetails(index) {
    const cv = state.callView;
    const group = cv.items[Number(index)];
    if (!group) { toast('Звонок не найден в загруженной странице. Обновите журнал.', 'error'); return; }
    const server = cv.servers.find((s) => s.id === cv.serverId);
    const legs = Array.isArray(group.records) ? group.records : [group];
    const status = callStatus(group.disposition);
    const recCount = Number(group.recording_count != null ? group.recording_count : (group.has_recording ? 1 : 0));
    const meta = (label, value) => `<div><span>${esc(label)}</span><b>${value}</b></div>`;
    const legsHTML = legs.map((leg, legIndex) => {
      const legStatus = callStatus(leg.disposition);
      const hasRec = Boolean(leg.has_recording && leg.id != null);
      const audio = hasRec ? `<div class="pcalls-audio">
          <audio controls preload="none" src="/api/calls/recording?server_id=${encodeURIComponent(cv.serverId)}&id=${encodeURIComponent(leg.id)}"></audio>
          <a class="pbtn pbtn-ghost pbtn-sm" href="/api/calls/recording?server_id=${encodeURIComponent(cv.serverId)}&id=${encodeURIComponent(leg.id)}&download=1">${icon('download')} Скачать</a>
        </div>` : `<p class="phint" style="margin-top:9px">Записи этого плеча нет — возможно, запись отключена в MikoPBX или файл недоступен.</p>`;
      return `<div class="pcalls-leg">
        <div class="pcalls-leg-head"><strong>Плечо ${legIndex + 1} <span class="pbadge ${legStatus.cls}">${esc(legStatus.label)}</span></strong><span class="pcalls-time-sub">${esc(fmtCallStamp(leg.start))}${leg.endtime ? ` — ${esc(fmtCallTime(leg.endtime))}` : ''}</span></div>
        <div class="pcalls-leg-grid">
          <div><span>Откуда</span>${callPartyHTML(leg.src_name, leg.src_num)}</div>
          <div><span>Куда</span>${callPartyHTML(leg.dst_name, leg.dst_num)}</div>
          <div><span>Линия входа</span><b>${esc(leg.from_account || '—')}</b></div>
          <div><span>Канал назначения</span><b>${esc(leg.dst_chan || '—')}</b></div>
          <div><span>Длительность</span><b>${fmtClock(leg.duration)}</b></div>
          <div><span>Разговор</span><b>${fmtClock(leg.billsec)}</b></div>
          <div><span>ID CDR</span><b>${esc(leg.id ?? '—')}</b></div>
        </div>
        ${audio}
      </div>`;
    }).join('');
    const body = `<div class="pcalls-details">
      <div class="pcalls-detail-grid">
        ${meta('Время', esc(fmtCallStamp(group.start)))}
        ${meta('Откуда', esc([group.src_name, group.src_num].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(' · ') || '—'))}
        ${meta('Куда', esc([group.dst_name, group.dst_num].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(' · ') || '—'))}
        ${meta('DID', group.did ? `<span class="pcode">${esc(group.did)}</span>` : '—')}
        ${meta('Статус', `<span class="pbadge ${status.cls}">${esc(status.label)}</span>`)}
        ${meta('Длительность', fmtClock(group.totalDuration != null ? group.totalDuration : group.duration))}
        ${meta('Разговор', fmtClock(group.totalBillsec != null ? group.totalBillsec : group.billsec))}
        ${meta('Записей', `${recCount} ${pluralRu(recCount, ['запись', 'записи', 'записей'])}`)}
        ${meta('Связка звонка', `<span class="pcode">${esc(group.linkedid || '—')}</span>`)}
      </div>
      <h4 class="pcalls-details-title">${icon('phone')} Плечи звонка <small>${legs.length} ${pluralRu(legs.length, ['плечо', 'плеча', 'плеч'])}</small></h4>
      ${legsHTML}
    </div>`;
    openModal({
      title: `Звонок · ${fmtCallStamp(group.start)}`,
      subtitle: `${server?.name || 'MikoPBX'} · ${group.linkedid || ''}`,
      body, wide: true,
      footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Закрыть</button>`,
    });
  }

  function callReportFilterSummary(filters) {
    const parts = [];
    if (filters.src_num) parts.push(`Откуда: ${filters.src_num}`);
    if (filters.dst_num) parts.push(`Куда: ${filters.dst_num}`);
    if (filters.did) parts.push(`DID: ${filters.did}`);
    if (filters.disposition) parts.push(`Статус: ${callStatus(filters.disposition).label}`);
    if (filters.search) parts.push(`Поиск: ${filters.search}`);
    return parts.length ? parts.join(' · ') : 'Дополнительные фильтры не заданы — в отчёт войдут все звонки за выбранный период.';
  }

  function openCallsReportModal() {
    const cv = state.callView;
    const report = cv.report || {};
    if (!(report.available && report.recipient)) { toast('Отправка отчётов на email сейчас недоступна. Проверьте настройки почты у администратора.', 'error', 5500); return; }
    const filters = readCallFilters();
    const server = cv.servers.find((s) => s.id === cv.serverId);
    const recipient = report.recipient;
    const [start, end] = callReportRangeDates('day');
    const periods = [
      ['day', 'День (сегодня)'], ['week', 'Неделя (7 дней)'], ['month', 'Месяц (30 дней)'],
      ['year', 'Год (365 дней)'], ['custom', 'Произвольный период'],
    ];
    const periodOptions = periods.map(([value, label]) => `<option value="${value}">${label}</option>`).join('');
    const body = `<form id="pCallsReportForm" autocomplete="off">
      <div class="pform-grid">
        <div class="pfield span-2"><label class="plabel" for="pReportRecipient">Получатель</label><input class="pinput" id="pReportRecipient" type="email" value="${attr(recipient)}" readonly><p class="phint">Отчёт отправляется только на email из профиля пользователя. Почтовый сервер задаёт администратор MIKOcfg.</p></div>
        <div class="pfield"><label class="plabel" for="pReportPeriod">Период отчёта</label><select class="pselect" id="pReportPeriod">${periodOptions}</select></div>
        <div class="pfield"><label class="plabel">Что попадёт в письмо</label><div class="pcalls-report-filters">${icon('mail')} <span>Сводка, последние 50 звонков и CSV-вложение с полным списком (до 2000 звонков).</span></div></div>
        <div class="pfield"><label class="plabel" for="pReportFrom">Дата с <small>для произвольного периода</small></label><input class="pinput" id="pReportFrom" type="date" value="${start}" readonly></div>
        <div class="pfield"><label class="plabel" for="pReportToDate">Дата по <small>включительно</small></label><input class="pinput" id="pReportToDate" type="date" value="${end}" readonly></div>
        <div class="pfield span-2"><label class="plabel">Фильтры из журнала</label><div class="pcalls-report-filters">${icon('sliders')} <span>${esc(callReportFilterSummary(filters))}</span></div><p class="phint">Период выбирается здесь и заменяет даты фильтра журнала; остальные фильтры сохраняются.</p></div>
      </div>
      <div class="pform-error" id="pReportError" hidden></div>
    </form>`;
    const root = openModal({
      title: 'Отчёт о звонках на email',
      subtitle: `${server?.name || 'MikoPBX'} · ${recipient}`,
      body, wide: true,
      footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Отмена</button><button class="pbtn pbtn-primary" type="submit" form="pCallsReportForm" id="pCallsReportSubmit">${icon('mail')} Отправить отчёт</button>`,
    });
    const periodSelect = $('#pReportPeriod', root);
    const fromInput = $('#pReportFrom', root), toInput = $('#pReportToDate', root);
    const syncPeriod = () => {
      const period = periodSelect.value;
      const editable = period === 'custom';
      fromInput.readOnly = !editable; toInput.readOnly = !editable;
      if (!editable) { const dates = callReportRangeDates(period); fromInput.value = dates[0]; toInput.value = dates[1]; }
    };
    periodSelect.addEventListener('change', syncPeriod);
    $('#pCallsReportForm', root).addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = $('#pReportError', root); err.hidden = true;
      const period = periodSelect.value;
      const dateFrom = fromInput.value, dateTo = toInput.value;
      if (period === 'custom') {
        const message = validateCallFilters({ ...filters, dateFrom, dateTo });
        if (message) { err.textContent = message; err.hidden = false; return; }
      }
      const btn = $('#pCallsReportSubmit', root); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Отправляем…';
      try {
        const res = await api('/api/calls/report', {
          method: 'POST',
          body: {
            server_id: cv.serverId, period, dateFrom, dateTo,
            src_num: filters.src_num, dst_num: filters.dst_num, did: filters.did,
            disposition: filters.disposition, search: filters.search, sort: filters.sort, order: filters.order,
          },
        });
        closeModal();
        toast(`${res.message || 'Отчёт отправлен.'}${res.truncated ? ' Выборка ограничена — см. примечание в письме.' : ''}`, 'success', 5500);
      } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.innerHTML = old; }
    });
  }

  function exportCallsCsv() {
    const cv = state.callView;
    if (!cv.items.length) { toast('На текущей странице нет звонков для экспорта.', 'info'); return; }
    const cell = (value) => `"${String(value ?? '').replace(/"/g, '""')}"`;
    const rows = [['Время', 'Откуда', 'Имя источника', 'Куда', 'DID', 'Статус', 'Длительность, с', 'Разговор, с', 'Записей', 'LinkedID']];
    cv.items.forEach((g) => {
      rows.push([
        g.start || '', g.src_num || '', g.src_name || '', g.dst_num || '', g.did || '',
        callStatus(g.disposition).label, g.totalDuration != null ? g.totalDuration : (g.duration || 0),
        g.totalBillsec != null ? g.totalBillsec : (g.billsec || 0),
        g.recording_count != null ? g.recording_count : (g.has_recording ? 1 : 0), g.linkedid || '',
      ]);
    });
    const csv = '\ufeff' + rows.map((row) => row.map(cell).join(';')).join('\r\n') + '\r\n';
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = `calls_${cv.filters.dateFrom}_${cv.filters.dateTo}.csv`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('CSV текущей страницы сохранён.', 'success');
  }

  async function submitCallFilters() {
    const cv = state.callView;
    const filters = readCallFilters();
    const error = validateCallFilters(filters);
    if (error) { toast(error, 'error'); return; }
    cv.filters = filters;
    await loadCallsData(true);
  }

  async function applyCallRange(range) {
    const cv = state.callView;
    const filters = readCallFilters();
    const [dateFrom, dateTo] = callRangeDates(range);
    filters.dateFrom = dateFrom; filters.dateTo = dateTo;
    const error = validateCallFilters(filters);
    if (error) { toast(error, 'error'); return; }
    cv.filters = filters;
    await loadCallsData(true);
  }

  async function onCallsClick(e) {
    const btn = e.target.closest('[data-call-act]'); if (!btn) return;
    const act = btn.dataset.callAct;
    if (act === 'refresh' || act === 'reload-servers') return loadCallsView();
    if (act === 'go-servers') return showView('servers');
    if (act === 'reset') { state.callView.filters = defaultCallFilters(); return loadCallsData(true); }
    if (act === 'range') return applyCallRange(btn.dataset.range);
    if (act === 'export') return exportCallsCsv();
    if (act === 'report') return openCallsReportModal();
    if (act === 'open') return openCallDetails(btn.dataset.index);
    if (act === 'prev' || act === 'next') {
      const cv = state.callView; const p = cv.pagination; if (!p) return;
      const limit = Number(p.limit || cv.filters.limit || 50);
      const offset = act === 'prev' ? Math.max(0, Number(p.offset || 0) - limit) : Number(p.offset || 0) + limit;
      cv.filters = { ...cv.filters, offset, limit };
      await loadCallsData(false);
    }
  }

  function onCallsSubmit(e) {
    if (e.target && e.target.id === 'pCallsFilter') { e.preventDefault(); submitCallFilters(); }
  }

  function onCallsChange(e) {
    if (e.target && e.target.id === 'pCallsServer') {
      const cv = state.callView; const sid = Number(e.target.value);
      if (!cv.servers.some((s) => s.id === sid)) return;
      cv.serverId = sid; if (!cv.filters) cv.filters = defaultCallFilters();
      cv.filters = { ...cv.filters, offset: 0 };
      loadCallsData(true);
    }
  }

  // ── Администрирование пользователей ──────────────────────────────────────
  async function loadAdminView() {
    const wrap = $('#pv-admin');
    try {
      const [u, s] = await Promise.all([api('/api/admin/users'), api('/api/admin/servers')]);
      state.adminUsers = u.items || []; state.adminServers = s.items || [];
      renderAdminView(wrap);
    } catch (e) { wrap.innerHTML = `<div class="pv-wrap"><div class="pform-error">${esc(e.message)}</div></div>`; }
  }

  function renderAdminView(wrap) {
    const users = state.adminUsers, servers = state.adminServers;
    const active = users.filter((u) => u.is_active).length, admins = users.filter((u) => u.role === 'admin' && u.is_active).length;
    const serverNames = new Map(servers.map((s) => [s.id, s.name]));
    const rows = users.map((u) => `<div class="pitem">
      <div class="pitem-main"><span class="pavatar ${u.role === 'admin' ? '' : 'is-lime'}">${esc(initials(u))}</span><div class="pitem-copy"><div class="pitem-title">${esc(u.full_name || u.username)} ${u.id === state.user.id ? '<span class="pbadge pbadge-muted">это вы</span>' : ''}<span class="pbadge ${u.role === 'admin' ? 'pbadge-admin' : 'pbadge-user'}">${u.role === 'admin' ? 'администратор' : 'пользователь'}</span>${u.is_active ? '' : '<span class="pbadge pbadge-danger">отключён</span>'}</div><div class="pitem-sub">${esc(u.username)} · ${esc(u.email)} · вход: ${esc(fmtDate(u.last_login_at))}</div><div class="pitem-sub">Конфигурации: ${u.config_count ?? 0} / ${u.config_limit} · MikoPBX: ${u.server_ids?.length ? u.server_ids.map((id) => esc(serverNames.get(id) || `#${id}`)).join(', ') : 'нет доступа'}</div></div></div>
      <div class="pitem-actions"><button class="pbtn pbtn-ghost pbtn-sm" type="button" data-aact="edit-user" data-id="${u.id}">${icon('edit')} Изменить</button><button class="pbtn pbtn-danger pbtn-sm pbtn-icon" type="button" data-aact="delete-user" data-id="${u.id}" ${u.id === state.user.id ? 'disabled title="Нельзя удалить себя"' : 'title="Удалить пользователя" aria-label="Удалить пользователя"'}>${icon('trash')}</button></div></div>`).join('');
    wrap.innerHTML = `<div class="pv-wrap"><div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Управление доступом</p><h1 class="pv-title">Пользователи и роли</h1><p class="pv-sub">Создавайте учётные записи, меняйте ФИО, email, роль и пароль, назначайте персональный лимит копий конфигураций и доступ к серверам MikoPBX. Пароли хранятся только в виде scrypt-хешей.</p></div><div class="pv-actions"><button class="pbtn pbtn-primary" type="button" data-aact="add-user">${icon('plus')} Добавить пользователя</button></div></div>
      <div class="pstats"><div class="pstat is-lime"><strong>${users.length}</strong><span>всего пользователей</span></div><div class="pstat"><strong>${active}</strong><span>активных учётных записей</span></div><div class="pstat is-violet"><strong>${admins}</strong><span>активных администраторов</span></div><div class="pstat is-aqua"><strong>${servers.length}</strong><span>серверов MikoPBX</span></div></div>
      <div class="plist">${rows || '<div class="pempty"><p>Пользователей пока нет.</p></div>'}</div>
      <div class="pcallout" style="margin-top:16px">${icon('info')}<span><b>Как выдать MikoPBX:</b> сначала добавьте сервер на вкладке «MikoPBX» (адрес, API-ключ), затем отметьте нужных пользователей в карточке сервера или в этом окне редактирования пользователя. Пользователь увидит только назначенные ему серверы.</span></div></div>`;
  }

  function openUserModal(user = null) {
    const isSelf = user && user.id === state.user.id;
    const assigned = new Set(user?.server_ids || []);
    const serverChoices = state.adminServers.map((s) => `<label class="pchoice"><input type="checkbox" name="pUserServers" value="${s.id}" ${assigned.has(s.id) ? 'checked' : ''}><span><strong>${esc(s.name)}</strong><small>${esc(s.base_url)}${s.enabled ? '' : ' · отключён'}</small></span></label>`).join('');
    const body = `<form id="pUserForm" autocomplete="off"><div class="pform-grid">
      <div class="pfield"><label class="plabel" for="pUsLogin">Логин <small>${user ? 'не меняется' : 'латиница, 3–32'}</small></label><input class="pinput" id="pUsLogin" type="text" maxlength="32" ${user ? 'disabled' : 'required'} value="${attr(user?.username || '')}" placeholder="ivanov" autocomplete="off"></div>
      <div class="pfield"><label class="plabel" for="pUsRole">Роль</label><select class="pselect" id="pUsRole" ${isSelf ? 'disabled title="Нельзя снять роль с себя"' : ''}><option value="user" ${user?.role !== 'admin' ? 'selected' : ''}>Пользователь</option><option value="admin" ${user?.role === 'admin' ? 'selected' : ''}>Администратор</option></select></div>
      <div class="pfield"><label class="plabel" for="pUsName">ФИО</label><input class="pinput" id="pUsName" type="text" maxlength="120" value="${attr(user?.full_name || '')}" placeholder="Иван Иванов"></div>
      <div class="pfield"><label class="plabel" for="pUsEmail">Email</label><input class="pinput" id="pUsEmail" type="email" maxlength="254" required value="${attr(user?.email || '')}" placeholder="ivanov@example.ru"></div>
      <div class="pfield"><label class="plabel" for="pUsPass">${user ? 'Новый пароль' : 'Пароль'} <small>${user ? 'пусто — не менять' : 'минимум 10 символов'}</small></label><input class="pinput" id="pUsPass" type="password" autocomplete="new-password" ${user ? '' : 'required'} placeholder="${user ? 'Оставьте пустым, чтобы не менять' : 'Буквы и цифры, от 10 символов'}"></div>
      <div class="pfield"><label class="plabel" for="pUsLimit">Лимит копий конфигураций <small>пусто — общий лимит</small></label><input class="pinput" id="pUsLimit" type="number" min="1" max="100" step="1" value="${user?.max_configs ?? ''}" placeholder="общий лимит"></div>
      <label class="pcheck-row span-2"><input type="checkbox" id="pUsActive" ${user ? (user.is_active ? 'checked' : '') : 'checked'} ${isSelf ? 'disabled' : ''}><span>Учётная запись активна (можно входить в MIKOcfg)</span></label>
      <div class="pfield span-2"><label class="plabel">Доступ к серверам MikoPBX <small>по API и веб-интерфейсу</small></label><div class="pchoice-list">${serverChoices || '<div class="phint">Серверы ещё не добавлены — это можно сделать позже на вкладке «MikoPBX».</div>'}</div></div></div>
      <div class="pform-error" id="pUserError" hidden></div></form>`;
    const root = openModal({ title: user ? 'Изменить пользователя' : 'Новый пользователь MIKOcfg', subtitle: user ? `${user.username} · создан ${fmtDate(user.created_at, false)}` : 'Учётная запись для работы в конструкторе и обмене с MikoPBX', body, wide: true,
      footer: `<button class="pbtn pbtn-ghost" type="button" data-pclose>Отмена</button><button class="pbtn pbtn-primary" type="submit" form="pUserForm" id="pUserSubmit">${icon('save')} Сохранить</button>` });
    $('#pUserForm', root).addEventListener('submit', async (e) => {
      e.preventDefault();
      const payload = { full_name: $('#pUsName').value.trim(), email: $('#pUsEmail').value.trim(), role: $('#pUsRole').value,
        is_active: $('#pUsActive').checked, server_ids: $$('input[name="pUserServers"]:checked', root).map((i) => Number(i.value)) };
      const lv = $('#pUsLimit').value.trim(); payload.max_configs = lv === '' ? null : Number(lv);
      const pwd = $('#pUsPass').value; if (pwd) payload.password = pwd;
      if (!user) payload.username = $('#pUsLogin').value.trim();
      const err = $('#pUserError'); err.hidden = true; const btn = $('#pUserSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Сохраняем…';
      try {
        if (user) await api(`/api/admin/users/${user.id}`, { method: 'PUT', body: payload });
        else await api('/api/admin/users', { method: 'POST', body: payload });
        if (isSelf) { const me = await api('/api/auth/me'); state.user = me.user; applyUser(me.user); state.configLimit = me.settings.config_copy_limit; }
        closeModal(); toast(user ? 'Данные пользователя обновлены.' : 'Пользователь создан.', 'success'); await loadAdminView();
      } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.innerHTML = old; }
    });
  }

  async function onAdminClick(e) {
    const btn = e.target.closest('[data-aact]'); if (!btn) return;
    const act = btn.dataset.aact, id = btn.dataset.id;
    if (act === 'add-user') return openUserModal(null);
    if (act === 'edit-user') return openUserModal(state.adminUsers.find((u) => u.id === Number(id)));
    if (act === 'delete-user') {
      const u = state.adminUsers.find((x) => x.id === Number(id));
      const yes = await confirmModal({ title: 'Удалить пользователя?', text: `Учётная запись «${u?.username || '#' + id}» и все её конфигурации, сессии и назначения серверов будут удалены без возможности восстановления.`, confirmLabel: 'Удалить пользователя', danger: true }); if (!yes) return;
      try { await api(`/api/admin/users/${id}`, { method: 'DELETE' }); toast('Пользователь удалён.', 'success'); await loadAdminView(); } catch (ex) { toast(ex.message, 'error', 6000); }
    }
  }

  // ── Настройки: лимиты и уведомления ──────────────────────────────────────
  async function loadSettingsView() {
    const wrap = $('#pv-settings');
    try { state.settings = await api('/api/admin/settings'); renderSettingsView(wrap); }
    catch (e) { wrap.innerHTML = `<div class="pv-wrap"><div class="pform-error">${esc(e.message)}</div></div>`; }
  }

  function notifChannelHTML(ch, data, title, ic, hint) {
    const email = ch === 'email', mm = ch === 'mattermost';
    const fields = email ? `<div class="pform-grid">
        <div class="pfield"><label class="plabel" for="pnEmailHost">SMTP-сервер</label><input class="pinput" id="pnEmailHost" type="text" value="${attr(data.host)}" placeholder="smtp.example.ru"></div>
        <div class="pfield"><label class="plabel" for="pnEmailPort">Порт</label><input class="pinput" id="pnEmailPort" type="number" min="1" max="65535" value="${attr(data.port || 587)}"></div>
        <div class="pfield"><label class="plabel" for="pnEmailSec">Шифрование</label><select class="pselect" id="pnEmailSec"><option value="starttls" ${data.security === 'starttls' ? 'selected' : ''}>STARTTLS (587)</option><option value="ssl" ${data.security === 'ssl' ? 'selected' : ''}>SSL/TLS (465)</option><option value="none" ${data.security === 'none' ? 'selected' : ''}>Без шифрования</option></select></div>
        <div class="pfield"><label class="plabel" for="pnEmailUser">Логин SMTP</label><input class="pinput" id="pnEmailUser" type="text" value="${attr(data.username)}" placeholder="необязательно"></div>
        <div class="pfield span-2"><label class="plabel" for="pnEmailPass">Пароль SMTP <small>${data.password_set ? 'сохранён — пустое значение не меняет' : 'не задан'}</small></label><input class="pinput" id="pnEmailPass" type="password" autocomplete="new-password" placeholder="${data.password_set ? '•••••••••••• (не менять)' : 'Пароль SMTP'}"></div>
        <div class="pfield"><label class="plabel" for="pnEmailFrom">Отправитель</label><input class="pinput" id="pnEmailFrom" type="email" value="${attr(data.from)}" placeholder="mikocfg@example.ru"></div>
        <div class="pfield"><label class="plabel" for="pnEmailTo">Получатели уведомлений <small>через запятую</small></label><input class="pinput" id="pnEmailTo" type="text" value="${attr(data.to)}" placeholder="admin@example.ru, ops@example.ru"></div></div>` :
      mm ? `<div class="pfield"><label class="plabel" for="pnMmUrl">Webhook URL <small>${data.webhook_set ? 'сохранён — пустое значение не меняет' : 'не задан'}</small></label><input class="pinput" id="pnMmUrl" type="password" autocomplete="new-password" placeholder="${data.webhook_set ? '•••••••••••• (не менять)' : 'https://chat.example.ru/hooks/…'}"></div>
        <div class="pform-grid" style="margin-top:10px"><div class="pfield"><label class="plabel" for="pnMmChannel">Канал <small>необязательно</small></label><input class="pinput" id="pnMmChannel" type="text" value="${attr(data.channel)}" placeholder="mikocfg-alerts"></div><div class="pfield"><label class="plabel" for="pnMmUser">Имя бота</label><input class="pinput" id="pnMmUser" type="text" value="${attr(data.username || 'MIKOcfg')}" placeholder="MIKOcfg"></div></div>` :
      `<div class="pfield"><label class="plabel" for="pnWhUrl">URL приёмника <small>${data.url_set ? 'сохранён — пустое значение не меняет' : 'не задан'}</small></label><input class="pinput" id="pnWhUrl" type="password" autocomplete="new-password" placeholder="${data.url_set ? '•••••••••••• (не менять)' : 'https://example.ru/hooks/mikocfg'}"></div>
        <div class="pfield" style="margin-top:10px"><label class="plabel" for="pnWhSecret">Секрет <small>${data.secret_set ? 'сохранён — пустое значение не меняет' : 'не задан'}</small></label><input class="pinput" id="pnWhSecret" type="password" autocomplete="new-password" placeholder="${data.secret_set ? '•••••••••••• (не менять)' : 'Передаётся в X-MIKOcfg-Secret'}"></div>
        <p class="phint" style="margin-top:8px">MIKOcfg отправит POST с JSON: <span class="pcode">event</span>, <span class="pcode">message</span>, <span class="pcode">data</span>, <span class="pcode">timestamp</span>.</p>`;
    const id = ch === 'email' ? 'pnEmailEnabled' : ch === 'mattermost' ? 'pnMmEnabled' : 'pnWhEnabled';
    return `<div class="pnotify-card" data-channel="${ch}"><div class="pnotify-head"><span class="pnotify-title">${icon(ic)} ${title}</span><label class="pswitch" title="Включить канал"><input type="checkbox" id="${id}" ${data.enabled ? 'checked' : ''}><span></span></label></div>${fields}<div class="pnotify-foot"><span>${hint}</span><button class="pbtn pbtn-ghost pbtn-sm" type="button" data-test-channel="${ch}">${icon('arrow')} Проверить</button></div></div>`;
  }

  function collectNotifications() {
    const v = (id) => $(id)?.value ?? '';
    const c = (id) => Boolean($(id)?.checked);
    return {
      email: { enabled: c('#pnEmailEnabled'), host: v('#pnEmailHost').trim(), port: Number(v('#pnEmailPort') || 587), security: v('#pnEmailSec'), username: v('#pnEmailUser').trim(), password: v('#pnEmailPass'), from: v('#pnEmailFrom').trim(), to: v('#pnEmailTo').trim() },
      mattermost: { enabled: c('#pnMmEnabled'), webhook_url: v('#pnMmUrl').trim(), channel: v('#pnMmChannel').trim(), username: v('#pnMmUser').trim() },
      webhook: { enabled: c('#pnWhEnabled'), url: v('#pnWhUrl').trim(), secret: v('#pnWhSecret').trim() },
    };
  }

  function renderSettingsView(wrap) {
    const st = state.settings, n = st.notifications;
    const logs = (st.logs || []).length ? `<div class="plogs">${st.logs.map((l) => `<div class="plog-row"><span>${esc(fmtDate(l.created_at))}</span><b>${esc(l.channel)}</b><span class="${l.status === 'ok' ? 'ok' : 'error'}">${l.status === 'ok' ? 'успешно' : 'ошибка'}</span><span>${esc(l.event)} — ${esc(l.detail)}</span></div>`).join('')}</div>` : '<p class="phint" style="margin-top:8px">Журнал пока пуст. Здесь появятся результаты проверок и отправленных уведомлений.</p>';
    wrap.innerHTML = `<div class="pv-wrap"><div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Системные параметры</p><h1 class="pv-title">Настройки MIKOcfg</h1><p class="pv-sub">Глобальные лимиты копий конфигураций и каналы уведомлений. Секреты (пароли SMTP, webhook-адреса) шифруются на сервере и никогда не возвращаются в браузер в открытом виде.</p></div><div class="pv-actions"><button class="pbtn pbtn-primary" type="button" id="pSettingsSave">${icon('save')} Сохранить настройки</button></div></div>
      <form id="pSettingsForm" autocomplete="off">
        <div class="psec"><div class="pcard pcard-pad"><div class="pcard-head"><div><h4 class="pcard-title">${icon('configs')} Копии конфигураций</h4><p class="pcard-sub">Общий лимит — сколько конфигураций (включая копии) может хранить один пользователь. Персональный лимит задаётся в карточке пользователя.</p></div></div><div class="pform-grid"><div class="pfield"><label class="plabel" for="pSetCopyLimit">Лимит копий по умолчанию <small>1–100</small></label><input class="pinput" id="pSetCopyLimit" type="number" min="1" max="100" step="1" required value="${st.config_copy_limit}"></div><div class="pfield"><label class="plabel" for="pSetExtStart">Начальный внутренний номер для IVR/очередей <small>100–99999</small></label><input class="pinput" id="pSetExtStart" type="number" min="100" max="99999" step="1" required value="${st.mikopbx_extension_start}"></div></div></div></div>
        <div class="psec"><div class="pcard pcard-pad"><div class="pcard-head"><div><h4 class="pcard-title">${icon('mail')} Отчёты о звонках на email</h4><p class="pcard-sub">Пользователи смогут отправлять отчёт по звонкам вручную из вкладки «Звонки» и настроить регулярную отправку в профиле: ежедневно, раз в неделю или раз в месяц. Используется SMTP-сервер из блока «Электронная почта» ниже; включать канал уведомлений необязательно — достаточно заполнить сервер, порт и отправителя.</p></div><label class="pswitch" title="Разрешить отчёты о звонках"><input type="checkbox" id="pReportEnabled" ${st.call_reports?.enabled ? 'checked' : ''}><span></span></label></div>
          <div class="pcallout">${icon('info')}<span>${n.email.host && n.email.from ? `Почтовый сервер: <span class="pcode">${esc(n.email.host)}:${esc(n.email.port)}</span> · отправитель <span class="pcode">${esc(n.email.from)}</span>` : 'Почтовый сервер пока не заполнен. Укажите SMTP-сервер, порт и отправителя в блоке «Электронная почта» — без этого отчёты не отправляются.'}</span></div></div></div>
        <div class="psec"><div class="psec-head"><div><h2 class="psec-title">${icon('webhook')} Уведомления</h2><p class="psec-sub">Каждое событие (сохранение, копирование, экспорт, применение, создание пользователя) отправляется во все включённые каналы. Кнопка «Проверить» сначала сохраняет форму, затем отправляет тестовое сообщение.</p></div></div>
          <div class="pnotify-grid">${notifChannelHTML('email', n.email, 'Электронная почта', 'mail', 'Письма о событиях и SMTP для отчётов')}${notifChannelHTML('mattermost', n.mattermost, 'Mattermost', 'chat', 'Входящий webhook канала')}${notifChannelHTML('webhook', n.webhook, 'Произвольный webhook', 'webhook', 'HTTP POST с JSON события')}</div>
          <div class="pform-error" id="pSettingsError" hidden></div></div>
      </form>
      <div class="psec"><div class="psec-head"><div><h2 class="psec-title">${icon('clock')} Журнал уведомлений</h2><p class="psec-sub">Последние 25 попыток отправки</p></div></div>${logs}</div></div>`;
    $('#pSettingsSave', wrap).addEventListener('click', () => saveSettingsView(true));
    $$('[data-test-channel]', wrap).forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true; const old = b.innerHTML; b.innerHTML = 'Проверяем…';
      const ok = await saveSettingsView(false);
      if (ok) {
        try { const res = await api('/api/admin/notifications/test', { method: 'POST', body: { channel: b.dataset.testChannel } }); toast(res.ok ? `Проверка канала: ${res.result.detail}` : `Канал не ответил: ${res.result.detail}`, res.ok ? 'success' : 'error', 5500); await loadSettingsView(); return; }
        catch (ex) { toast(ex.message, 'error', 6000); }
      }
      b.disabled = false; b.innerHTML = old;
    }));
  }

  async function saveSettingsView(showToast) {
    const err = $('#pSettingsError'); if (err) err.hidden = true;
    const payload = { config_copy_limit: Number($('#pSetCopyLimit').value), mikopbx_extension_start: Number($('#pSetExtStart').value), notifications: collectNotifications(), call_reports: { enabled: Boolean($('#pReportEnabled')?.checked) } };
    try {
      const res = await api('/api/admin/settings', { method: 'PUT', body: payload });
      state.settings = res;
      if (showToast) { toast('Настройки сохранены.', 'success'); await loadSettingsView(); }
      else { // после сохранения форма перерисовывается, чтобы не оставлять секреты в полях
        state.settings = res; renderSettingsView($('#pv-settings'));
      }
      return true;
    } catch (e) { if (err) { err.textContent = e.message; err.hidden = false; } toast(e.message, 'error', 5500); return false; }
  }

  // ── Профиль и смена пароля ───────────────────────────────────────────────
  async function loadProfileView() {
    const wrap = $('#pv-profile');
    try {
      const [me, schedule] = await Promise.all([api('/api/auth/me'), api('/api/calls/schedule')]);
      applyUser(me.user); renderProfileView(wrap, me.user, schedule);
    }
    catch (e) { wrap.innerHTML = `<div class="pv-wrap"><div class="pform-error">${esc(e.message)}</div></div>`; }
  }

  function renderProfileView(wrap, u, schedData = {}) {
    wrap.innerHTML = `<div class="pv-wrap"><div class="pv-head"><div class="pv-head-copy"><p class="peyebrow">Учётная запись</p><h1 class="pv-title">Профиль и безопасность</h1><p class="pv-sub">Измените ФИО, email и пароль. Логин и роль назначает администратор; при смене пароля все остальные активные сессии завершаются.</p></div></div>
      <div class="pform-grid" style="align-items:start"><div class="pcard pcard-pad"><div class="pcard-head"><div><h4 class="pcard-title">${icon('user')} Личные данные</h4><p class="pcard-sub">${esc(u.username)} · ${u.role === 'admin' ? 'администратор' : 'пользователь'} · создан ${esc(fmtDate(u.created_at, false))}</p></div><span class="pbadge ${u.role === 'admin' ? 'pbadge-admin' : 'pbadge-user'}">${u.role === 'admin' ? 'администратор' : 'пользователь'}</span></div>
        <form id="pProfileForm" class="pstack" autocomplete="off"><div class="pfield"><label class="plabel" for="pProfName">ФИО</label><input class="pinput" id="pProfName" type="text" maxlength="120" value="${attr(u.full_name || '')}" placeholder="Иван Иванов"></div><div class="pfield"><label class="plabel" for="pProfEmail">Email</label><input class="pinput" id="pProfEmail" type="email" required maxlength="254" value="${attr(u.email)}"></div><p class="phint">Логин: <span class="pcode">${esc(u.username)}</span> · последний вход: ${esc(fmtDate(u.last_login_at))}</p><div class="pform-error" id="pProfError" hidden></div><div class="pform-ok" id="pProfOk" hidden></div><button class="pbtn pbtn-primary" type="submit" id="pProfSubmit">${icon('save')} Сохранить профиль</button></form></div>
        <div class="pcard pcard-pad"><div class="pcard-head"><div><h4 class="pcard-title">${icon('key')} Смена пароля</h4><p class="pcard-sub">Минимум 10 символов, буквы и цифры. Не используйте пароль от других сервисов.</p></div></div>
        <form id="pPasswordForm" class="pstack" autocomplete="off"><div class="pfield"><label class="plabel" for="pPwdCurrent">Текущий пароль</label><input class="pinput" id="pPwdCurrent" type="password" autocomplete="current-password" required></div><div class="pfield"><label class="plabel" for="pPwdNew">Новый пароль</label><input class="pinput" id="pPwdNew" type="password" autocomplete="new-password" minlength="10" required placeholder="От 10 символов, буквы и цифры"></div><div class="pfield"><label class="plabel" for="pPwdRepeat">Повторите новый пароль</label><input class="pinput" id="pPwdRepeat" type="password" autocomplete="new-password" minlength="10" required></div><div class="pform-error" id="pPwdError" hidden></div><div class="pform-ok" id="pPwdOk" hidden></div><button class="pbtn pbtn-soft" type="submit" id="pPwdSubmit">${icon('shieldCheck')} Изменить пароль</button></form></div></div></div>`;
    const sched = schedData?.schedule || {};
    const schedServers = Array.isArray(schedData?.servers) ? schedData.servers : [];
    const schedReport = schedData?.report || {};
    const schedEmail = u.email || schedData?.recipient || '';
    const schedDisabled = schedServers.length ? '' : 'disabled';
    const frequencyOptions = [['daily', 'Ежедневно'], ['weekly', 'Раз в неделю'], ['monthly', 'Раз в месяц']]
      .map(([value, label]) => `<option value="${value}" ${String(sched.frequency || 'daily') === value ? 'selected' : ''}>${label}</option>`).join('');
    const weekdayNames = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
    const weekdayOptions = weekdayNames.map((name, index) => `<option value="${index + 1}" ${Number(sched.weekday || 1) === index + 1 ? 'selected' : ''}>${name}</option>`).join('');
    const serverOptions = schedServers.map((s) => `<option value="${s.id}" ${Number(sched.server_id) === s.id ? 'selected' : ''}>${esc(s.name)}${s.enabled ? '' : ' (отключён)'}</option>`).join('');
    const scheduleFrequency = String(sched.frequency || 'daily');
    const periodHint = scheduleFrequency === 'weekly'
      ? 'Отчёт формируется за последние 7 дней (по состоянию на вчера).'
      : scheduleFrequency === 'monthly'
        ? 'Отчёт формируется за последние 30 дней (по состоянию на вчера).'
        : 'Отчёт формируется за предыдущий день.';
    let schedWarning = '';
    if (!schedReport.enabled) schedWarning = `<div class="pcallout">${icon('info')}<span>Администратор ещё не включил отправку отчётов о звонках на email.</span></div>`;
    else if (!schedReport.smtp_ready) schedWarning = `<div class="pcallout">${icon('info')}<span>Почтовый сервер для отчётов ещё не настроен администратором MIKOcfg.</span></div>`;
    else if (!schedServers.length) schedWarning = `<div class="pcallout">${icon('info')}<span>Вам пока не назначен ни один сервер MikoPBX.</span></div>`;
    const lastStatus = sched.last_status === 'ok' && sched.last_sent_at
      ? `Последняя отправка: ${esc(fmtDate(sched.last_sent_at))}`
      : sched.last_status === 'error'
        ? `Последняя ошибка: ${esc(sched.last_error || 'неизвестная')} (${esc(fmtDate(sched.last_attempt_at))})`
        : 'Автоматическая отправка ещё не выполнялась.';
    const scheduleCard = `<div class="pcard pcard-pad" style="grid-column:1/-1">
      <div class="pcard-head"><div><h4 class="pcard-title">${icon('mail')} Автоматические отчёты о звонках</h4><p class="pcard-sub">Письмо с отчётом будет отправляться на email из профиля по расписанию. Время — по серверу MIKOcfg${schedData.timezone ? ` (${esc(schedData.timezone)})` : ''}.</p></div></div>
      ${schedWarning}
      <form id="pReportSchedForm" class="pstack" autocomplete="off">
        <label class="pcheck-row"><input type="checkbox" id="pReportSchedEnabled" ${sched.enabled ? 'checked' : ''} ${schedDisabled}><span>Отправлять отчёт автоматически</span></label>
        <div class="pform-grid" style="margin-top:10px">
          <div class="pfield span-2"><label class="plabel" for="pReportSchedServer">Сервер MikoPBX</label><select class="pselect" id="pReportSchedServer" ${schedDisabled}>${serverOptions || '<option value="">Нет назначенных серверов</option>'}</select></div>
          <div class="pfield"><label class="plabel" for="pReportSchedFreq">Частота</label><select class="pselect" id="pReportSchedFreq" ${schedDisabled}>${frequencyOptions}</select></div>
          <div class="pfield"><label class="plabel" for="pReportSchedTime">Время отправки</label><input class="pinput" id="pReportSchedTime" type="time" value="${attr(sched.send_time || '08:00')}" ${schedDisabled}></div>
          <div class="pfield" id="pReportSchedWeekdayWrap"><label class="plabel" for="pReportSchedWeekday">День недели</label><select class="pselect" id="pReportSchedWeekday" ${schedDisabled}>${weekdayOptions}</select></div>
          <div class="pfield" id="pReportSchedDayWrap"><label class="plabel" for="pReportSchedDay">День месяца <small>1–31</small></label><input class="pinput" id="pReportSchedDay" type="number" min="1" max="31" step="1" value="${attr(sched.day_of_month || 1)}" ${schedDisabled}></div>
        </div>
        <p class="phint" id="pReportSchedPeriodHint">${periodHint}</p>
        <p class="phint">Получатель: <span class="pcode" id="pReportRecipient">${esc(schedEmail)}</span> · ${lastStatus}</p>
        <div class="pform-error" id="pReportSchedError" hidden></div>
        <div class="pform-ok" id="pReportSchedOk" hidden></div>
        <button class="pbtn pbtn-primary" type="submit" id="pReportSchedSubmit" ${schedDisabled}>${icon('save')} Сохранить расписание</button>
      </form>
    </div>`;
    const profileGrid = wrap.querySelector('.pform-grid');
    if (profileGrid) profileGrid.insertAdjacentHTML('beforeend', scheduleCard);
    const scheduleForm = $('#pReportSchedForm', wrap);
    if (scheduleForm) {
      const frequencySelect = $('#pReportSchedFreq', wrap);
      const syncFrequencyFields = () => {
        const value = frequencySelect.value;
        $('#pReportSchedWeekdayWrap', wrap).hidden = value !== 'weekly';
        $('#pReportSchedDayWrap', wrap).hidden = value !== 'monthly';
        $('#pReportSchedPeriodHint', wrap).textContent = value === 'weekly'
          ? 'Отчёт формируется за последние 7 дней (по состоянию на вчера).'
          : value === 'monthly'
            ? 'Отчёт формируется за последние 30 дней (по состоянию на вчера).'
            : 'Отчёт формируется за предыдущий день.';
      };
      frequencySelect.addEventListener('change', syncFrequencyFields);
      syncFrequencyFields();
      scheduleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const err = $('#pReportSchedError', wrap), ok = $('#pReportSchedOk', wrap);
        err.hidden = true; ok.hidden = true;
        const btn = $('#pReportSchedSubmit', wrap); btn.disabled = true;
        const old = btn.innerHTML; btn.innerHTML = 'Сохраняем…';
        try {
          await api('/api/calls/schedule', { method: 'PUT', body: {
            enabled: $('#pReportSchedEnabled', wrap).checked,
            server_id: Number($('#pReportSchedServer', wrap).value || 0),
            frequency: frequencySelect.value,
            send_time: $('#pReportSchedTime', wrap).value,
            weekday: Number($('#pReportSchedWeekday', wrap).value || 1),
            day_of_month: Number($('#pReportSchedDay', wrap).value || 1)
          } });
          ok.textContent = 'Расписание сохранено.'; ok.hidden = false;
          toast('Расписание отчётов сохранено.', 'success');
        } catch (ex) { err.textContent = ex.message; err.hidden = false; }
        btn.disabled = false; btn.innerHTML = old;
      });
    }
    $('#pProfileForm', wrap).addEventListener('submit', async (e) => {
      e.preventDefault(); const err = $('#pProfError'), ok = $('#pProfOk'); err.hidden = true; ok.hidden = true;
      const btn = $('#pProfSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Сохраняем…';
      try {
        const res = await api('/api/auth/profile', { method: 'PUT', body: { full_name: $('#pProfName').value.trim(), email: $('#pProfEmail').value.trim() } });
        applyUser(res.user);
        const recipient = $('#pReportRecipient', wrap); if (recipient) recipient.textContent = res.user.email;
        ok.textContent = 'Профиль сохранён.'; ok.hidden = false; toast('Профиль обновлён.', 'success');
      } catch (ex) { err.textContent = ex.message; err.hidden = false; } btn.disabled = false; btn.innerHTML = old;
    });
    $('#pPasswordForm', wrap).addEventListener('submit', async (e) => {
      e.preventDefault(); const err = $('#pPwdError'), ok = $('#pPwdOk'); err.hidden = true; ok.hidden = true;
      const cur = $('#pPwdCurrent').value, nw = $('#pPwdNew').value, rp = $('#pPwdRepeat').value;
      if (nw !== rp) { err.textContent = 'Новые пароли не совпадают.'; err.hidden = false; return; }
      const btn = $('#pPwdSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Меняем…';
      try {
        const res = await api('/api/auth/change-password', { method: 'POST', body: { current_password: cur, new_password: nw } });
        state.csrf = res.csrfToken; $('#pPwdCurrent').value = ''; $('#pPwdNew').value = ''; $('#pPwdRepeat').value = '';
        ok.textContent = res.message || 'Пароль изменён.'; ok.hidden = false; toast('Пароль изменён.', 'success');
      } catch (ex) { err.textContent = ex.message; err.hidden = false; } btn.disabled = false; btn.innerHTML = old;
    });
  }

  // ── Глобальные обработчики ───────────────────────────────────────────────
  $('#pLoginForm').addEventListener('submit', async (e) => {
    e.preventDefault(); const err = $('#pLoginError'); err.hidden = true;
    const btn = $('#pLoginSubmit'); btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = 'Проверяем…';
    try {
      const res = await api('/api/auth/login', { method: 'POST', body: { login: $('#pLoginUser').value.trim(), password: $('#pLoginPass').value }, skipAuthRedirect: true });
      $('#pLoginPass').value = '';
      await enterApp(res.user, res.csrfToken, 'editor', true);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.innerHTML = old; }
  });

  $('#pBar').addEventListener('click', async (e) => {
    const nav = e.target.closest('[data-pnav]');
    if (nav) { await showView(nav.dataset.pnav); return; }
    if (e.target.closest('#pSaveBtn')) { openSaveDialog(); return; }
    if (e.target.closest('#pUserBtn')) { const m = $('#pUserMenu'); m.hidden = !m.hidden; $('#pUserBtn').setAttribute('aria-expanded', String(!m.hidden)); return; }
    if (e.target.closest('#pLogoutBtn')) {
      try { await api('/api/auth/logout', { method: 'POST', body: {} }); } catch (_) {}
      handleSignedOut(); showAuth(''); return;
    }
  });
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.pbar-user-wrap')) { const m = $('#pUserMenu'); if (m) m.hidden = true; const b = $('#pUserBtn'); if (b) b.setAttribute('aria-expanded', 'false'); }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { const m = $('#pUserMenu'); if (m && !m.hidden) { m.hidden = true; $('#pUserBtn').setAttribute('aria-expanded', 'false'); } const root = $('#pModalRoot'); if (root && !root.hidden) closeModal(); }
  });
  $('#pModalRoot').addEventListener('click', (e) => { const btn = e.target.closest('[data-pclose]'); if (btn && e.target === btn) closeModal(); });

  $('#pv-configs').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-cact]'); if (!btn) return;
    const act = btn.dataset.cact, id = btn.dataset.id;
    if (act === 'new') return newConfigFromLibrary();
    if (act === 'open') return openConfig(id);
    if (act === 'copy') return copyConfig(id);
    if (act === 'delete') return deleteConfig(id);
    if (act === 'json') return downloadConfigJSON(id);
    if (act === 'exchange') return openExchangeModal(id);
  });
  $('#pv-configs').addEventListener('change', async (e) => {
    const box = e.target.closest('input[data-default-cfg]');
    if (!box) return;
    await setDefaultConfig(box.dataset.defaultCfg, box.checked);
  });
  $('#pv-servers').addEventListener('click', onServersClick);
  $('#pv-calls').addEventListener('click', onCallsClick);
  $('#pv-calls').addEventListener('submit', onCallsSubmit);
  $('#pv-calls').addEventListener('change', onCallsChange);
  $('#pv-admin').addEventListener('click', onAdminClick);

  // ── Старт ────────────────────────────────────────────────────────────────
  (async function init() {
    try {
      const me = await api('/api/auth/me', { skipAuthRedirect: true });
      await enterApp(me.user, me.csrfToken, 'editor', true);
    } catch (e) {
      $('#pLoading').hidden = true;
      showAuth(e.status === 401 ? '' : `Не удалось связаться с сервером MIKOcfg: ${e.message}`);
    }
  })();
})();
