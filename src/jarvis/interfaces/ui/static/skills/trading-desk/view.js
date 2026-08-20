/**
 * Vue Trading Desk — jarvis-skills
 * Cockpit trading temps réel : cotations ES/NQ/Or, niveaux clés, budget de
 * risque du jour, dernières idées journalisées, compte à rebours session US.
 * Futures uniquement — jamais de CFD, jamais d'ordre passé depuis la vue.
 *
 * Données RÉELLES via l'API Jarvis :
 *   /api/trading/quotes · /api/trading/journal/today
 * Compte à rebours session US (America/New_York) calculé côté client.
 *
 * Dépend de : _shared.js. Chrome commun via <style> partagé (#jx-chrome-css),
 * même contrat que system-monitor.
 */
(function () {
  if (!window.Jarvis?.views) return;

  const VIEW_ID = 'trading-desk';
  const STYLE_ID = 'td-styles';
  const QUOTES_MS = 10000;  // polling /api/trading/quotes
  const JOURNAL_MS = 15000; // polling /api/trading/journal/today
  const CLOCK_MS = 1000;

  const INSTRUMENTS = ['ES', 'NQ', 'GC'];

  /* ─── CHROME PARTAGÉ (identique aux autres vues — injecté une seule fois) ── */
  const JX_CHROME_CSS_ID = 'jx-chrome-css';
  const JX_CHROME_CSS = `
    .jx-chrome { position:absolute; inset:0; z-index:6; pointer-events:none; font-family:var(--sans,"Geist",system-ui,sans-serif); }
    .jx-chrome > * { pointer-events:auto; }
    .jx-context { position:absolute; top:28px; right:32px; display:flex; align-items:center; gap:14px; font-family:var(--mono,monospace); font-size:10.5px; letter-spacing:.06em; color:var(--fg-2,rgba(220,232,255,.58)); font-variant-numeric:tabular-nums; }
    .jx-context .sep { width:1px; height:11px; background:var(--line-2,rgba(220,232,255,.1)); }
    .jx-context .muted { color:var(--fg-3,rgba(220,232,255,.4)); letter-spacing:.12em; text-transform:uppercase; font-size:9.5px; }
    .jx-context .live { display:flex; align-items:center; gap:6px; color:var(--green,#36D399); letter-spacing:.18em; text-transform:uppercase; font-size:9px; }
    .jx-context .live::before { content:""; width:6px; height:6px; border-radius:50%; background:var(--green,#36D399); box-shadow:0 0 8px rgba(54,211,153,.55); animation:jx-pulse 2.4s ease-in-out infinite; }
    @keyframes jx-pulse { 0%,100%{ opacity:1 } 50%{ opacity:.45 } }
    .jx-navhint { position:absolute; bottom:28px; right:32px; display:flex; align-items:center; gap:14px; font-family:var(--mono,monospace); font-size:9.5px; letter-spacing:.08em; color:var(--fg-3,rgba(220,232,255,.4)); }
    .jx-navhint .k { border:1px solid var(--line-2,rgba(220,232,255,.1)); border-radius:3px; padding:1px 5px; color:var(--fg-2,rgba(220,232,255,.58)); }
    .jx-badge { display:inline-flex; align-items:center; gap:6px; font-family:var(--mono,monospace); font-size:9.5px; letter-spacing:.12em; text-transform:uppercase; padding:3px 7px; border-radius:var(--r-1,4px); border:1px solid var(--line-2,rgba(220,232,255,.1)); color:var(--fg-2,rgba(220,232,255,.58)); }
    .jx-badge.green  { color:var(--green,#36D399); border-color:rgba(54,211,153,.32); background:var(--green-soft,rgba(54,211,153,.1)); }
    .jx-badge.red    { color:var(--red,#E5484D); border-color:rgba(229,72,77,.32); background:rgba(229,72,77,.1); }
    .jx-badge.gold   { color:var(--gold,#B8963E); border-color:rgba(184,150,62,.32); background:var(--gold-soft,rgba(184,150,62,.1)); }
    .jx-badge .dot { width:5px; height:5px; border-radius:50%; background:currentColor; }
  `;
  function jxEnsureChromeCss() {
    if (document.getElementById(JX_CHROME_CSS_ID)) return;
    const s = document.createElement('style');
    s.id = JX_CHROME_CSS_ID; s.textContent = JX_CHROME_CSS;
    document.head.appendChild(s);
  }

  /* ─── CSS de la vue ──────────────────────────────────────────────────────── */
  const CSS = `
    #trading-desk-container { font-family:var(--sans,"Geist",system-ui,sans-serif); color:var(--fg-1,rgba(220,232,255,.78)); background:var(--bg-0,#06080D); overflow:hidden; }
    .td-content { position:absolute; left:36px; right:36px; top:84px; bottom:84px; display:flex; flex-direction:column; gap:16px; z-index:3; }
    .td-card { border:1px solid var(--line-1,rgba(220,232,255,.06)); border-radius:var(--r-3,12px); background:var(--bg-1,#0A0E16); position:relative; transition:background .3s, border-color .3s; }
    .td-eyebrow { font-family:var(--mono,monospace); font-size:9px; letter-spacing:.2em; text-transform:uppercase; color:var(--fg-3,rgba(220,232,255,.4)); }

    /* Palier 1 — cotations */
    .td-quotes { display:grid; grid-template-columns:1fr 1fr 1fr; gap:16px; height:172px; flex-shrink:0; }
    .td-quote { padding:18px 22px; display:flex; flex-direction:column; gap:10px; justify-content:center; }
    .td-quote-label { font-size:12.5px; color:var(--fg-1,rgba(220,232,255,.82)); }
    .td-quote-price-row { display:flex; align-items:baseline; gap:10px; }
    .td-quote-price { font-family:var(--serif,"Geist"); font-weight:300; font-size:34px; letter-spacing:-.03em; color:var(--fg-0,#DCE8FF); font-variant-numeric:tabular-nums; }
    .td-quote-chg { font-family:var(--mono,monospace); font-size:12px; font-variant-numeric:tabular-nums; }
    .td-quote-chg.up { color:var(--green,#36D399); }
    .td-quote-chg.down { color:var(--red,#E5484D); }
    .td-quote-ranges { font-family:var(--mono,monospace); font-size:10px; color:var(--fg-3,rgba(220,232,255,.4)); letter-spacing:.02em; line-height:1.6; }
    .td-quote-ranges b { color:var(--fg-2,rgba(220,232,255,.58)); font-weight:400; }
    .td-quote-stale { opacity:.4; }

    /* Palier 2 — budget de risque + journal */
    .td-mid { flex:1; display:grid; grid-template-columns:1fr 1.4fr; gap:16px; min-height:0; }
    .td-panel { padding:20px 22px; display:flex; flex-direction:column; min-height:0; }
    .td-panel > .td-eyebrow { margin-bottom:4px; flex-shrink:0; }
    .td-risk-hero { display:flex; align-items:flex-end; gap:8px; margin:8px 0 12px; }
    .td-risk-num { font-family:var(--serif,"Geist"); font-weight:300; font-size:48px; line-height:.9; letter-spacing:-.04em; color:var(--fg-0,#DCE8FF); font-variant-numeric:tabular-nums; }
    .td-risk-lbl { font-family:var(--mono,monospace); font-size:10px; letter-spacing:.1em; text-transform:uppercase; color:var(--fg-3,rgba(220,232,255,.4)); padding-bottom:8px; }
    .td-risk-track { height:6px; background:var(--bg-3,#161B26); border-radius:3px; overflow:hidden; margin:6px 0 16px; }
    .td-risk-fill { height:100%; width:0%; border-radius:3px; background:linear-gradient(90deg,var(--accent,#4A9EFF),#6BB0FF); transition:width .6s cubic-bezier(.4,0,.2,1), background .3s; }
    .td-risk-fill.warn { background:linear-gradient(90deg,var(--gold,#B8963E),#D9AE5C); }
    .td-risk-fill.crit { background:linear-gradient(90deg,var(--red,#E5484D),#F17075); }
    .td-risk-stats { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
    .td-risk-stat .k { font-family:var(--mono,monospace); font-size:9px; letter-spacing:.12em; text-transform:uppercase; color:var(--fg-3,rgba(220,232,255,.4)); }
    .td-risk-stat .v { font-family:var(--serif,"Geist"); font-weight:300; font-size:20px; color:var(--fg-0,#DCE8FF); margin-top:5px; font-variant-numeric:tabular-nums; }

    .td-journal-list { flex:1; overflow-y:auto; display:flex; flex-direction:column; gap:10px; margin-top:6px; padding-right:4px; }
    .td-journal-empty { font-family:var(--mono,monospace); font-size:11px; color:var(--fg-3,rgba(220,232,255,.4)); padding:24px 0; text-align:center; }
    .td-je { padding:12px 14px; border-radius:var(--r-2,8px); background:var(--bg-2,rgba(220,232,255,.03)); border:1px solid var(--line-1,rgba(220,232,255,.06)); }
    .td-je-head { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:6px; }
    .td-je-instrument { font-size:12.5px; color:var(--fg-0,#DCE8FF); }
    .td-je-instrument .dir { font-family:var(--mono,monospace); font-size:9.5px; letter-spacing:.08em; text-transform:uppercase; padding:2px 6px; border-radius:3px; margin-left:8px; }
    .td-je-instrument .dir.long { color:var(--green,#36D399); background:var(--green-soft,rgba(54,211,153,.1)); }
    .td-je-instrument .dir.short { color:var(--red,#E5484D); background:rgba(229,72,77,.1); }
    .td-je-risk { font-family:var(--mono,monospace); font-size:10.5px; color:var(--fg-2,rgba(220,232,255,.58)); }
    .td-je-levels { font-family:var(--mono,monospace); font-size:10px; color:var(--fg-3,rgba(220,232,255,.4)); margin-bottom:4px; }
    .td-je-thesis { font-size:11.5px; color:var(--fg-2,rgba(220,232,255,.62)); line-height:1.4; }

    /* Palier 3 — bandeau bas (session US) */
    .td-bot { height:88px; display:grid; grid-template-columns:2fr 1fr 1fr; gap:16px; flex-shrink:0; }
    .td-cell { padding:14px 20px; display:flex; flex-direction:column; gap:6px; justify-content:center; }
    .td-cell-l { font-family:var(--mono,monospace); font-size:9px; letter-spacing:.12em; text-transform:uppercase; color:var(--fg-3,rgba(220,232,255,.4)); }
    .td-cell-v { font-family:var(--serif,"Geist"); font-weight:300; font-size:22px; color:var(--fg-0,#DCE8FF); font-variant-numeric:tabular-nums; }
    .td-cell-sub { font-family:var(--mono,monospace); font-size:9.5px; color:var(--fg-3,rgba(220,232,255,.34)); }
  `;

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const s = document.createElement('style'); s.id = STYLE_ID; s.textContent = CSS;
    document.head.appendChild(s);
  }

  /* ─── État interne ──────────────────────────────────────────────────────── */
  let container = null, quotesTimer = null, journalTimer = null, clockTimer = null;
  let _visible = false, _domBuilt = false;

  const INSTRUMENT_LABEL = { ES: 'S&P 500 e-mini', NQ: 'Nasdaq 100 e-mini', GC: 'Or' };

  /* ─── Helpers ───────────────────────────────────────────────────────────── */
  function setText(id, v) { const el = document.getElementById(id); if (el) el.textContent = v; }
  function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
  function fmtPrice(v) { return v == null ? '—' : Number(v).toFixed(2); }
  function apiFetch(path) {
    return fetch(window.location.origin + path).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  /* ─── Construction du DOM ───────────────────────────────────────────────── */
  function quoteCard(instrument) {
    return `<div class="td-card td-quote" id="td-quote-${instrument}">
      <span class="td-quote-label">${INSTRUMENT_LABEL[instrument]} <span style="opacity:.5">(${instrument})</span></span>
      <div class="td-quote-price-row">
        <span class="td-quote-price" id="td-price-${instrument}">—</span>
        <span class="td-quote-chg" id="td-chg-${instrument}">—</span>
      </div>
      <div class="td-quote-ranges">
        <div>Jour : <b id="td-dayrange-${instrument}">—</b></div>
        <div>1 mois : <b id="td-monthrange-${instrument}">—</b></div>
      </div>
    </div>`;
  }

  function buildDOM() {
    const chrome = document.createElement('div');
    chrome.className = 'jx-chrome';
    chrome.innerHTML = `
      <div class="jx-context">
        <span class="muted">FUTURES · PAS DE CFD</span>
        <span class="sep"></span>
        <span class="live">Live</span>
        <span class="sep"></span>
        <span id="td-clock">—</span>
      </div>
      <div class="jx-navhint"><span class="k">journal seul — aucun ordre</span></div>`;

    const content = document.createElement('div');
    content.className = 'td-content';
    content.innerHTML = `
      <!-- Palier 1 : cotations -->
      <div class="td-quotes">
        ${quoteCard('ES')}
        ${quoteCard('NQ')}
        ${quoteCard('GC')}
      </div>

      <!-- Palier 2 : budget de risque + journal -->
      <div class="td-mid">
        <div class="td-card td-panel" id="td-panel-risk">
          <span class="td-eyebrow">Budget de risque · aujourd'hui</span>
          <div class="td-risk-hero">
            <span class="td-risk-num" id="td-risk-used">0.00%</span>
            <span class="td-risk-lbl">/ <span id="td-risk-limit">1.00%</span> max</span>
          </div>
          <div class="td-risk-track"><div class="td-risk-fill" id="td-risk-fill"></div></div>
          <div class="td-risk-stats">
            <div class="td-risk-stat"><div class="k">Idées journalisées</div><div class="v" id="td-risk-count">0</div></div>
            <div class="td-risk-stat"><div class="k">Capital réf.</div><div class="v" id="td-risk-capital">—</div></div>
          </div>
        </div>
        <div class="td-card td-panel" id="td-panel-journal">
          <span class="td-eyebrow">Journal · idées d'aujourd'hui</span>
          <div class="td-journal-list" id="td-journal-list">
            <div class="td-journal-empty">Aucune idée journalisée aujourd'hui.</div>
          </div>
        </div>
      </div>

      <!-- Palier 3 : session US -->
      <div class="td-bot">
        <div class="td-card td-cell">
          <span class="td-cell-l">Session US · cash equities (America/New_York)</span>
          <span class="td-cell-v" id="td-session-state">—</span>
          <span class="td-cell-sub" id="td-session-sub">—</span>
        </div>
        <div class="td-card td-cell">
          <span class="td-cell-l">Heure New York</span>
          <span class="td-cell-v" id="td-ny-time">—</span>
        </div>
        <div class="td-card td-cell">
          <span class="td-cell-l">Compte à rebours</span>
          <span class="td-cell-v" id="td-countdown">—</span>
        </div>
      </div>`;

    container.appendChild(content);
    container.appendChild(chrome);
    _domBuilt = true;
  }

  /* ─── Mise à jour cotations ─────────────────────────────────────────────── */
  function updateQuotes(data) {
    const quotes = (data && data.quotes) || {};
    INSTRUMENTS.forEach((instrument) => {
      const q = quotes[instrument];
      const card = document.getElementById(`td-quote-${instrument}`);
      if (!q) { if (card) card.classList.add('td-quote-stale'); return; }
      if (card) card.classList.remove('td-quote-stale');

      setText(`td-price-${instrument}`, fmtPrice(q.last));
      const up = q.change >= 0;
      const chgEl = document.getElementById(`td-chg-${instrument}`);
      if (chgEl) {
        chgEl.textContent = `${up ? '+' : ''}${fmtPrice(q.change)} (${up ? '+' : ''}${q.change_pct.toFixed(2)}%)`;
        chgEl.className = 'td-quote-chg ' + (up ? 'up' : 'down');
      }
      setText(`td-dayrange-${instrument}`, `${fmtPrice(q.day_low)} — ${fmtPrice(q.day_high)}`);
      if (q.month_low != null && q.month_high != null) {
        setText(`td-monthrange-${instrument}`, `${fmtPrice(q.month_low)} — ${fmtPrice(q.month_high)}`);
      }
    });
  }

  /* ─── Mise à jour journal / budget de risque ────────────────────────────── */
  function updateJournal(data) {
    if (!data) return;
    const entries = data.entries || [];
    const maxPct = data.max_risk_pct ?? 1.0;
    const usedPct = data.total_risk_pct ?? 0;
    const ratio = maxPct > 0 ? (usedPct / maxPct) * 100 : 0;

    setText('td-risk-used', `${usedPct.toFixed(2)}%`);
    setText('td-risk-limit', `${maxPct.toFixed(2)}%`);
    setText('td-risk-count', String(entries.length));
    if (data.capital_usd != null) setText('td-risk-capital', `${Math.round(data.capital_usd).toLocaleString('en-US')} $`);

    const fill = document.getElementById('td-risk-fill');
    if (fill) {
      fill.style.width = `${Math.min(100, Math.max(0, ratio))}%`;
      fill.className = 'td-risk-fill' + (ratio >= 100 ? ' crit' : ratio >= 70 ? ' warn' : '');
    }

    const list = document.getElementById('td-journal-list');
    if (!list) return;
    if (!entries.length) {
      list.innerHTML = '<div class="td-journal-empty">Aucune idée journalisée aujourd\'hui.</div>';
      return;
    }
    list.innerHTML = entries.map((e) => `
      <div class="td-je">
        <div class="td-je-head">
          <span class="td-je-instrument">${esc(INSTRUMENT_LABEL[e.instrument] || e.instrument)}<span class="dir ${esc(e.direction)}">${esc(e.direction)}</span></span>
          <span class="td-je-risk">${(e.risk_pct_of_capital ?? 0).toFixed(2)}% · R:R ${(e.reward_risk_ratio ?? 0).toFixed(2)}</span>
        </div>
        <div class="td-je-levels">entrée ${fmtPrice(e.entry)} · stop ${fmtPrice(e.stop)} · cible ${fmtPrice(e.target)} · ${e.size} contrat${e.size > 1 ? 's' : ''}</div>
        <div class="td-je-thesis">${esc(e.thesis || '')}</div>
      </div>`).join('');
  }

  /* ─── Session US (calcul client, America/New_York) ──────────────────────── */
  function nyParts(now) {
    const fmt = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York', hour12: false,
      weekday: 'short', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit',
    });
    const parts = {};
    fmt.formatToParts(now).forEach((p) => { parts[p.type] = p.value; });
    return parts;
  }

  function updateSession() {
    const now = new Date();
    const p = nyParts(now);
    const timeStr = `${p.hour}:${p.minute}:${p.second}`;
    setText('td-ny-time', timeStr);

    const weekday = p.weekday; // "Mon".."Sun"
    const isWeekend = weekday === 'Sat' || weekday === 'Sun';
    const minutesNow = Number(p.hour) * 60 + Number(p.minute) + Number(p.second) / 60;
    const OPEN = 9 * 60 + 30, CLOSE = 16 * 60;

    const open = !isWeekend && minutesNow >= OPEN && minutesNow < CLOSE;
    setText('td-session-state', open ? 'OUVERTE' : 'FERMÉE');
    const stateEl = document.getElementById('td-session-state');
    if (stateEl) stateEl.style.color = open ? 'var(--green,#36D399)' : 'var(--fg-0,#DCE8FF)';
    setText('td-session-sub', 'Ouverture 9h30 · Clôture 16h00 (heure NY)');

    let targetMinutes, label;
    if (isWeekend) {
      // Prochaine ouverture = lundi 9h30 — approximation en jours restants + heure d'ouverture.
      const daysToMonday = weekday === 'Sat' ? 2 : 1;
      const secs = daysToMonday * 86400 - (minutesNow * 60) + OPEN * 60;
      setText('td-countdown', fmtCountdown(secs));
      return;
    } else if (!open && minutesNow < OPEN) {
      targetMinutes = OPEN; label = 'avant ouverture';
    } else if (!open && minutesNow >= CLOSE) {
      targetMinutes = 24 * 60 + OPEN; label = 'avant ouverture';
    } else {
      targetMinutes = CLOSE; label = 'avant clôture';
    }
    const secsRemaining = (targetMinutes - minutesNow) * 60;
    setText('td-countdown', fmtCountdown(secsRemaining));
  }

  function fmtCountdown(totalSeconds) {
    let s = Math.max(0, Math.round(totalSeconds));
    const h = Math.floor(s / 3600); s -= h * 3600;
    const m = Math.floor(s / 60); s -= m * 60;
    if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
    return `${m}m ${String(s).padStart(2, '0')}s`;
  }

  /* ─── Fetch / timers ─────────────────────────────────────────────────────── */
  async function fetchQuotes() { try { updateQuotes(await apiFetch('/api/trading/quotes')); } catch (_) {} }
  async function fetchJournal() { try { updateJournal(await apiFetch('/api/trading/journal/today')); } catch (_) {} }
  function startPolling() {
    stopPolling();
    fetchQuotes(); fetchJournal();
    quotesTimer = setInterval(fetchQuotes, QUOTES_MS);
    journalTimer = setInterval(fetchJournal, JOURNAL_MS);
  }
  function stopPolling() {
    clearInterval(quotesTimer); quotesTimer = null;
    clearInterval(journalTimer); journalTimer = null;
  }
  function startClock() {
    stopClock();
    const tick = () => {
      const el = document.getElementById('td-clock');
      if (el) el.textContent = new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      updateSession();
    };
    tick(); clockTimer = setInterval(tick, CLOCK_MS);
  }
  function stopClock() { clearInterval(clockTimer); clockTimer = null; }

  /* ─── Container ──────────────────────────────────────────────────────────── */
  function ensureContainer() {
    if (container) return;
    jxEnsureChromeCss(); injectStyle();
    container = document.createElement('div');
    container.id = `${VIEW_ID}-container`;
    Object.assign(container.style, { position: 'fixed', inset: '0', zIndex: '2', display: 'none', opacity: '0', transition: 'opacity .35s ease' });
    document.body.appendChild(container);
  }

  /* ─── Enregistrement ─────────────────────────────────────────────────────── */
  Jarvis.views.register(VIEW_ID, {
    meta: {
      name: 'Trading Desk',
      desc: 'Cockpit trading temps réel — cotations ES/NQ/Or, budget de risque, journal, session US',
      glyph: 'TRD',
      tags: ['trading', 'futures', 'marchés', 'dashboard', 'risque'],
    },

    show(params = {}) {
      ensureContainer();
      if (_visible) return;
      _visible = true;
      if (!_domBuilt) buildDOM();
      container.style.display = 'block';
      container.getBoundingClientRect();
      container.style.opacity = '1';
      startClock(); startPolling();
    },

    hide() {
      if (!container) return;
      _visible = false;
      container.style.opacity = '0';
      stopPolling(); stopClock();
      setTimeout(() => { if (!_visible && container) container.style.display = 'none'; }, 360);
    },

    command(cmd, params = {}) {
      switch (cmd) {
        case 'show': this.show(params); break;
        case 'hide': this.hide(); break;
        case 'refresh': fetchQuotes(); fetchJournal(); break;
        // commandes inconnues ignorées silencieusement
      }
    },
  });
})();
