// The Birgir card for Home Assistant dashboards: the last uitruk, a list, or a kazerne that turns into the alarm.
// Plain JavaScript without a build step: what is in the repository is what runs.

const ACTIVE_MS = 10 * 60 * 1000;
const FORMS = ['laatste', 'lijst', 'kazerne'];
const HOT = ['rea', 'high', 'med'];
const SERVICE_ICON = { fire: 'mdi:fire-truck', ambulance: 'mdi:ambulance', police: 'mdi:police-badge', knrm: 'mdi:ferry' };

const TEXT = {
  nl: {
    empty: 'Nog geen meldingen.',
    pick: 'Kies een kazerne of filter in de instellingen van deze kaart.',
    latest: 'laatste meldingen',
    days: ['dag zonder<br>incident', 'dagen zonder<br>incident'],
    month: 'deze maand',
    year: 'dit jaar',
    all: 'Alles in Birgir',
    offline: 'Geen verbinding met Birgir',
    away: 'van huis',
    about: 'ca.',
    form: 'Vorm',
    devices: 'Kazernes en filters',
    count: 'Aantal in de lijst',
    title: 'Titel (niet verplicht)',
    laatste: 'Laatste uitruk met kaart',
    lijst: 'Lijst',
    kazerne: 'Kazerne, wordt alarm bij P1 en P2',
    description: 'Meldingen van je kazerne: laatste uitruk, lijst of kazernescherm.',
  },
  en: {
    empty: 'No calls yet.',
    pick: 'Choose a station or filter in the settings of this card.',
    latest: 'latest calls',
    days: ['day without<br>incident', 'days without<br>incident'],
    month: 'this month',
    year: 'this year',
    all: 'All in Birgir',
    offline: 'No connection to Birgir',
    away: 'from home',
    about: 'approx.',
    form: 'Form',
    devices: 'Stations and filters',
    count: 'Number in the list',
    title: 'Title (optional)',
    laatste: 'Latest call with map',
    lijst: 'List',
    kazerne: 'Station, becomes the alarm on P1 and P2',
    description: 'Calls of your station: the latest one, a list or the station screen.',
  },
};
const textOf = (hass) => TEXT[(hass?.locale?.language ?? hass?.language ?? 'nl').startsWith('nl') ? 'nl' : 'en'];

const ENTITIES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ENTITIES[c]);

/** Only a web address may become a link. */
const href = (url) => (/^https?:\/\//.test(url ?? '') ? esc(url) : '');

const where = (m) => [m.street, m.place].filter(Boolean).join(', ');

/** An icon by name only: `mdi:fire`. */
const icon = (m) => (/^mdi:[a-z0-9-]+$/.test(m.icon ?? '') ? `<ha-icon icon="${m.icon}" aria-hidden="true"></ha-icon>` : '');

const badge = (m) =>
  m.priority_label ? `<span class="pr ${esc(m.priority)}">${esc(m.priority_label)}</span>` : '';

const chips = (m, max = 6) => {
  const vehicles = m.vehicles ?? [];
  const more = vehicles.length - max;
  return (
    vehicles.slice(0, max).map((v) => `<span class="chip">${esc(v)}</span>`).join('') +
    (more > 0 ? `<span class="chip">+${more}</span>` : '')
  );
};

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  a { color: inherit; text-decoration: none; display: block; }
  a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .pad { padding: 14px 16px; }
  .map { width: 100%; display: block; aspect-ratio: 1200 / 630; object-fit: cover; }
  .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .foot { margin-top: 12px; }
  .r { margin-left: auto; }
  .title { font-size: 16px; font-weight: 500; flex: 1; min-width: 0; }
  .row > ha-icon, .item > ha-icon { color: var(--secondary-text-color); --mdc-icon-size: 20px; flex: none; }
  .alarm .away { font-size: 15px; margin-top: 3px; }
  .sub { color: var(--secondary-text-color); font-size: 13px; line-height: 20px; }
  .pr { font-weight: 700; font-size: 12px; line-height: 20px; color: #fff; background: #546e7a; border-radius: 5px;
        padding: 0 7px; flex: none; }
  .pr.rea, .pr.high { background: #c62828; }
  .pr.med { background: #b45309; }
  .chip { border: 1px solid var(--divider-color); background: var(--secondary-background-color); border-radius: 6px;
          padding: 1px 8px; font: 500 13px/20px var(--code-font-family, ui-monospace, monospace); }
  .head { display: flex; gap: 8px; align-items: center; font-size: 17px; font-weight: 500; padding: 14px 16px 10px; }
  .head .sub { margin-left: auto; font-weight: 400; }
  .head ha-icon { color: #d32f2f; --mdc-icon-size: 22px; }
  .item { display: flex; gap: 12px; align-items: center; padding: 9px 0; margin: 0 16px;
          border-top: 1px solid var(--divider-color); }
  .item > div { flex: 1; min-width: 0; }
  .item .t { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .item .sub { white-space: nowrap; }
  .days { display: flex; align-items: center; gap: 14px; font-size: 16px; line-height: 20px; padding: 0 16px 14px; }
  .big { font: 700 54px/58px var(--code-font-family, ui-monospace, monospace); }
  .vehicles { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; padding: 0 16px 14px; }
  .vehicle { background: var(--secondary-background-color); border-radius: 10px; padding: 10px 12px; font-size: 13px;
             line-height: 20px; }
  .vehicle > b { font-size: 14px; }
  .vehicle .n { margin-top: 6px; }
  .alarm { border: 2px solid #d32f2f; border-radius: inherit; }
  .bar { display: flex; gap: 10px; align-items: center; background: #c62828; color: #fff; padding: 12px 16px;
         font-size: 20px; font-weight: 700; }
  .bar .r { font-family: var(--code-font-family, ui-monospace, monospace); }
  .alarm .what { font-size: 27px; line-height: 33px; font-weight: 700; overflow-wrap: anywhere; }
  .alarm .where { font-size: 19px; line-height: 26px; margin-top: 5px; }
  .left { height: 5px; background: var(--secondary-background-color); }
  .left i { display: block; height: 100%; background: #d32f2f; }
  .all { padding: 10px 16px 14px; color: var(--primary-color); font-weight: 500; font-size: 13px; }
  .off { padding: 8px 16px; font-size: 13px; color: var(--error-color); }
  .empty { padding: 16px; color: var(--secondary-text-color); }
`;

class BirgirCard extends HTMLElement {
  #config;
  #hass;
  #drawn = '';
  #tick;
  #card;

  setConfig(config) {
    const form = config.form ?? 'laatste';
    if (!FORMS.includes(form)) throw new Error(`form: ${FORMS.join(', ')}`);
    const devices = [config.devices ?? []].flat();
    this.#config = { ...config, form, devices };
    this.#drawn = '';
    this.#draw();
  }

  set hass(hass) {
    this.#hass = hass;
    this.#draw();
  }

  connectedCallback() {
    this.#draw();
  }

  disconnectedCallback() {
    clearInterval(this.#tick);
    this.#tick = undefined;
  }

  getCardSize() {
    return { laatste: 6, lijst: 1 + (this.#config?.count ?? 5), kazerne: 5 }[this.#config?.form ?? 'laatste'];
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  /** What each chosen device has now, by the entities' translation keys (their names can be changed). */
  #followed() {
    const { entities, states, devices } = this.#hass;
    return this.#config.devices.map((id) => {
      const found = { name: devices?.[id]?.name_by_user || devices?.[id]?.name || '', vehicles: [] };
      for (const entity of Object.values(entities)) {
        if (entity.device_id !== id || entity.platform !== 'birgir') continue;
        const state = states[entity.entity_id];
        if (!state) continue;
        if (entity.translation_key === 'voertuig') found.vehicles.push(state);
        else found[entity.translation_key] = state;
      }
      return found;
    });
  }

  /** The inzetten of all chosen devices together, each once, newest first. */
  #list(followed) {
    const seen = new Map();
    for (const f of followed)
      for (const m of f.laatste_melding?.attributes.meldingen ?? [])
        if (!seen.has(m.incident ?? m.code)) seen.set(m.incident ?? m.code, m);
    return [...seen.values()].sort((a, b) => Date.parse(b.received_at) - Date.parse(a.received_at));
  }

  #when(m, clock) {
    const at = new Date(m.received_at);
    const language = this.#hass.locale?.language ?? 'nl';
    const timeZone = this.#hass.locale?.time_zone === 'server' ? this.#hass.config.time_zone : undefined;
    const today = at.toLocaleDateString(language, { timeZone }) === new Date().toLocaleDateString(language, { timeZone });
    const time = at.toLocaleTimeString(language, { hour: '2-digit', minute: '2-digit', timeZone });
    if (today) return time;
    const day = at.toLocaleDateString(language, {
      weekday: clock ? 'short' : undefined, day: 'numeric', month: 'short', timeZone,
    });
    return clock ? `${day} · ${time}` : day;
  }

  /** "2,3 km van huis"; a pin that stands for a whole area gives no tenths. */
  #away(m) {
    if (typeof m.distance_km !== 'number') return '';
    const t = textOf(this.#hass);
    const km = m.precise ? m.distance_km : Math.max(1, Math.round(m.distance_km));
    const digits = m.precise && m.distance_km < 10 ? 1 : 0;
    const number = km.toLocaleString(this.#hass.locale?.language ?? 'nl', { maximumFractionDigits: digits });
    return `${m.precise ? '' : `${t.about} `}${number} km ${t.away}`;
  }

  #link(url, content, className = '') {
    const to = href(url);
    return to
      ? `<a class="${className}" href="${to}" target="_blank" rel="noopener">${content}</a>`
      : `<div class="${className}">${content}</div>`;
  }

  #latest(m, followed) {
    // The integration's own picture where it is this melding's: Home Assistant fetches it once for every screen.
    const own = followed.find((f) => f.laatste_melding?.attributes.code === m.code)?.kaart?.attributes.entity_picture;
    const image = m.image ? (own ? esc(own) : href(m.image)) : '';
    return this.#link(
      m.url,
      `${image ? `<img class="map" src="${image}" alt="">` : ''}
       <div class="pad"><div class="row">${badge(m)}<span class="title">${esc(m.title)}</span>${icon(m)}</div>
       <div class="sub">${esc([where(m), this.#away(m)].filter(Boolean).join(' · '))}</div>
       <div class="row foot">${chips(m)}<span class="sub r">${esc(this.#when(m, true))}</span></div></div>`,
    );
  }

  #alarm(m, followed) {
    const own = followed.find((f) => f.laatste_melding?.attributes.code === m.code)?.kaart?.attributes.entity_picture;
    const image = m.image ? (own ? esc(own) : href(m.image)) : '';
    const label = [m.priority_label, m.service_name].filter(Boolean).join(' · ');
    return this.#link(
      m.url,
      `<div class="bar">${icon(m) || '<ha-icon icon="mdi:alarm-light"></ha-icon>'}${esc(label)}<span class="r" data-since></span></div>
       <div class="pad"><div class="what">${esc(m.title)}</div><div class="where">${esc(where(m))}</div>
       <div class="sub away">${esc(this.#away(m))}</div>
       <div class="row foot">${chips(m, 12)}</div></div>
       ${image ? `<img class="map" src="${image}" alt="">` : ''}
       <div class="left"><i data-left></i></div>`,
      'alarm',
    );
  }

  #rows(list, title, t) {
    return `<div class="head">${esc(title)}<span class="sub">${t.latest}</span></div>${list
      .map((m) =>
        this.#link(
          m.url,
          `${icon(m)}${badge(m)}<div><div class="t">${esc(m.title)}</div><div class="sub">${esc(where(m))}</div></div>
           <span class="sub">${esc(this.#when(m, false))}</span>`,
          'item',
        ),
      )
      .join('')}`;
  }

  #kazerne(f, t) {
    const days = f.dagen_zonder_incident?.state;
    const known = days !== undefined && !Number.isNaN(Number(days));
    const service = f.laatste_melding?.attributes.service;
    const vehicles = [...f.vehicles]
      .filter((v) => v.state !== 'unavailable')
      .sort((a, b) => String(a.attributes.number).localeCompare(String(b.attributes.number)))
      .map(
        (v) => `<div class="vehicle"><b>${esc(v.attributes.number)}</b>
          <div class="sub">${esc(v.attributes.type)}</div>
          <div class="n"><b>${esc(v.attributes.month)}</b> ${t.month}</div><div><b>${esc(v.state)}</b> ${t.year}</div></div>`,
      )
      .join('');
    return `${this.#link(
      f.laatste_melding?.attributes.birgir_url,
      `<ha-icon icon="${SERVICE_ICON[service] ?? 'mdi:fire-truck'}"></ha-icon>${esc(f.name)}`,
      'head',
    )}
      ${known ? `<div class="days"><span class="big">${esc(String(days).padStart(2, '0'))}</span><span>${t.days[Number(days) === 1 ? 0 : 1]}</span></div>` : ''}
      ${vehicles ? `<div class="vehicles">${vehicles}</div>` : ''}`;
  }

  #draw() {
    if (!this.#hass || !this.#config || !this.isConnected) return;
    const t = textOf(this.#hass);
    const { form, count = 5 } = this.#config;
    const followed = this.#followed();
    const list = this.#list(followed);
    const title = this.#config.title || followed.map((f) => f.name).filter(Boolean).join(', ');
    const active = list.find(
      (m) => HOT.includes(m.priority) && Date.now() - Date.parse(m.received_at) < ACTIVE_MS,
    );
    const alarm = form === 'kazerne' && active;

    let body;
    if (followed.length === 0) body = `<div class="empty">${t.pick}</div>`;
    else if (alarm) body = this.#alarm(active, followed);
    else if (form === 'kazerne') body = followed.map((f) => this.#kazerne(f, t)).join('');
    else if (list.length === 0) body = `<div class="empty">${t.empty}</div>`;
    else if (form === 'lijst')
      body =
        this.#rows(list.slice(0, count), title, t) +
        this.#link(followed[0].laatste_melding?.attributes.birgir_url, t.all, 'all');
    else body = this.#latest(list[0], followed);

    // Said plainly: a card that shows nothing new because it hears nothing is worse than none.
    if (followed.some((f) => f.verbinding?.state === 'off'))
      body = `<div class="off" role="status">${t.offline}</div>${body}`;

    if (body !== this.#drawn) {
      if (!this.#card) {
        const root = this.attachShadow({ mode: 'open' });
        root.innerHTML = `<style>${STYLE}</style><ha-card></ha-card>`;
        this.#card = root.querySelector('ha-card');
      }
      this.#card.innerHTML = body;
      this.#drawn = body;
    }
    this.#follow(alarm ? Date.parse(active.received_at) : undefined);
  }

  /** The alarm's clock, which also turns the card back into the kazerne after ten minutes. */
  #follow(since) {
    clearInterval(this.#tick);
    this.#tick = undefined;
    if (since === undefined) return;
    const step = () => {
      const gone = Math.max(0, Date.now() - since);
      if (gone >= ACTIVE_MS) return this.#draw();
      const seconds = Math.floor(gone / 1000);
      const clock = this.#card.querySelector('[data-since]');
      const left = this.#card.querySelector('[data-left]');
      if (clock)
        clock.textContent = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
      if (left) left.style.width = `${100 - (gone / ACTIVE_MS) * 100}%`;
    };
    step();
    if (Date.now() - since < ACTIVE_MS) this.#tick = setInterval(step, 1000);
  }

  static getConfigForm() {
    const t = textOf(document.querySelector('home-assistant')?.hass);
    return {
      schema: [
        { name: 'devices', required: true, selector: { device: { integration: 'birgir', multiple: true } } },
        {
          name: 'form',
          required: true,
          default: 'laatste',
          selector: { select: { mode: 'dropdown', options: FORMS.map((value) => ({ value, label: t[value] })) } },
        },
        { name: 'title', selector: { text: {} } },
        { name: 'count', selector: { number: { min: 1, max: 10, mode: 'box' } } },
      ],
      computeLabel: ({ name }) => t[name],
    };
  }

  static getStubConfig(hass) {
    const device = Object.values(hass.entities).find((e) => e.platform === 'birgir' && e.device_id)?.device_id;
    return { form: 'laatste', devices: device ? [device] : [] };
  }
}

// Home Assistant's app may replace window.customElements while it starts (a polyfill), and this script can be there
// first: an element defined too early is then unknown to every dashboard. So wait until the app itself is defined.
function register() {
  if (!window.customElements.get('home-assistant')) {
    setTimeout(register, 20);
    return;
  }
  if (!window.customElements.get('birgir-card')) window.customElements.define('birgir-card', BirgirCard);
}
register();

window.customCards = window.customCards ?? [];
if (!window.customCards.some((card) => card.type === 'birgir-card'))
  window.customCards.push({
    type: 'birgir-card',
    name: 'Birgir',
    description: TEXT[navigator.language.startsWith('nl') ? 'nl' : 'en'].description,
    preview: true,
    documentationURL: 'https://github.com/birger-nl/birgir-homeassistant',
  });
