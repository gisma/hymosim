/* English message IDs; translations never touch registry values or API identifiers. */
"use strict";
window.appI18n = (() => {
  const supported = ["en", "de"], catalogs = new Map(), bindings = new Set();
  let cleanupQueued = false;
  let language = "en", revision = 0;
  const numberFormats = new Map();
  const interpolate = (message, values) => message.replace(/\{(\w+)\}/g, (match, key) => {
    const value = values[key];
    if (typeof value !== "number" || !Number.isFinite(value)) return String(value ?? match);
    if (!numberFormats.has(language)) numberFormats.set(language, new Intl.NumberFormat(language,
      {useGrouping: false, maximumFractionDigits: 20}));
    return numberFormats.get(language).format(value);
  });
  const missing = new Set();
  const translate = (key, values = {}) => {
    key = catalogs.get("en")?.issues[key] || key;
    const messages = catalogs.get(language)?.messages;
    if (messages && !(key in messages)) missing.add(key);
    return interpolate(messages?.[key] ?? catalogs.get("en")?.messages[key] ?? key, values);
  };
  class Message extends String {
    constructor(key, values = {}) { super(key); this.key = key; this.values = values; }
    toString() { return translate(this.key, this.values); }
    valueOf() { return this.toString(); }
    [Symbol.toPrimitive]() { return this.toString(); }
  }
  function set(node, value, attribute = "textContent") {
    if (!node) return;
    node.stationMessages ||= new Map();
    if (value instanceof Message || typeof value === "function") { node.stationMessages.set(attribute, value); bindings.add(node); }
    else node.stationMessages.delete(attribute);
    if (!cleanupQueued) {
      cleanupQueued = true;
      queueMicrotask(() => {
        for (const bound of bindings) if (!bound.isConnected || !bound.stationMessages.size) bindings.delete(bound);
        cleanupQueued = false;
      });
    }
    const rendered = typeof value === "function" ? value() : value;
    if (attribute === "textContent") node.textContent = String(rendered ?? "");
    else node.setAttribute(attribute, String(rendered ?? ""));
  }
  const t = (key, values) => new Message(key, values);
  function staticText(root = document) {
    for (const node of root.querySelectorAll("[data-i18n]")) set(node, t(node.dataset.i18n));
    for (const attribute of ["aria-label", "placeholder", "title"]) {
      for (const node of root.querySelectorAll(`[data-i18n-${attribute}]`)) set(node, t(node.getAttribute(`data-i18n-${attribute}`)), attribute);
    }
  }
  async function change(next, persist = true) {
    if (!supported.includes(next)) return;
    const request = ++revision;
    if (!catalogs.has(next)) {
      const response = await fetch(`/i18n/app.${next}.json`);
      if (!response.ok) throw Error("Language catalog unavailable.");
      const catalog = await response.json();
      if (catalog.language !== next) throw Error("Invalid language catalog.");
      catalogs.set(next, catalog);
    }
    if (request !== revision) return;
    language = next;
    document.documentElement.lang = language;
    for (const chooser of document.querySelectorAll("[data-language-chooser], #station-language")) chooser.value = language;
    staticText();
    for (const node of bindings) {
      if (!node.isConnected) { bindings.delete(node); continue; }
      for (const [attribute, message] of node.stationMessages) {
        const rendered = typeof message === "function" ? message() : message;
        if (attribute === "textContent") node.textContent = String(rendered ?? "");
        else node.setAttribute(attribute, String(rendered ?? ""));
      }
    }
    if (persist) {
      try { localStorage.setItem("burgwaldhydro.language", language); localStorage.removeItem("burgwaldhydro.help-language"); } catch { /* Optional preference. */ }
      if (new URLSearchParams(location.search).has("lang")) {
        const url = new URL(location.href); url.searchParams.set("lang", language);
        history.replaceState(null, "", url);
      }
    }
    document.dispatchEvent(new CustomEvent("station-language-change", {detail: language}));
  }
  const label = value => String(value).replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
  const issue = code => t(catalogs.get("en")?.issues[code] || label(code));
  function error(message) {
    const value = String(message);
    if (catalogs.get("en")?.messages[value] !== undefined) return t(value);
    if (value.startsWith("Cannot confirm assignment: ")) return t("Cannot confirm assignment: {issues}", {issues: value.slice(27).split(", ").map(code => String(issue(code))).join(", ")});
    const overlap = value.match(/^Device already has an overlapping deployment: (.+)$/);
    if (overlap) return t("Device already has an overlapping deployment: {id}", {id: overlap[1]});
    const field = value.match(/^(\w+) (is required|must be text|must be a finite number)\.$/);
    if (field) return t("{field}: {reason}", {field: t(label(field[1])), reason: t(field[2])});
    const range = value.match(/^(\w+) must be finite and between (.+) and (.+)\.$/);
    if (range) return t("{field} must be between {minimum} and {maximum}.", {field: t(label(range[1])), minimum: range[2], maximum: range[3]});
    console.error("Request diagnostic:", value);
    return t("The request could not be completed. Please refresh or contact an administrator.");
  }
  function date(value, precision) {
    if (!value) return t("Open");
    const parsed = new Date(precision === "day" ? value + "T00:00:00Z" : value);
    if (!Number.isFinite(parsed.getTime())) return value;
    const formatted = new Intl.DateTimeFormat(language, {dateStyle: "medium", timeZone: "UTC"}).format(parsed);
    if (precision === "day") return t("{date} · day known", {date: formatted});
    const clock = new Intl.DateTimeFormat(language, {hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: "UTC"}).format(parsed);
    const fraction = value.match(/\.(\d+)(?:Z|[+-]\d{2}:\d{2})$/)?.[1];
    return formatted + " " + clock + (fraction && /[1-9]/.test(fraction) ? (language === "de" ? "," : ".") + fraction : "") + " UTC";
  }
  let preferred;
  try { preferred = localStorage.getItem("burgwaldhydro.language") || localStorage.getItem("burgwaldhydro.help-language"); } catch { /* Optional preference. */ }
  const requested = new URLSearchParams(location.search).get("lang");
  preferred = supported.includes(requested) ? requested : supported.includes(preferred) ? preferred : "en";
  const ready = change("en", false).then(() => change(preferred, true)).catch(async () => {
    if (preferred !== "en") { try { await change("en", false); return; } catch { /* Built-in English fallback. */ } }
    language = "en"; document.documentElement.lang = "en"; staticText();
  });
  for (const chooser of document.querySelectorAll("[data-language-chooser], #station-language")) chooser.addEventListener("change", event => {
    change(event.target.value).catch(() => {
      event.target.value = language;
      const message = document.getElementById("message");
      if (message) { set(message, t("The language could not be loaded. Please try again.")); message.hidden = false; }
    });
  });
  const known = value => catalogs.get("en")?.messages[value] !== undefined || catalogs.get("en")?.issues[value]
    ? t(value) : value;
  const plural = (one, other, count, values = {}) => t(
    new Intl.PluralRules(language).select(count) === "one" ? one : other, {count, ...values});
  document.addEventListener("invalid", event => {
    if (typeof event.target.setCustomValidity !== "function") return;
    event.target.setCustomValidity(String(t(event.target.validity.valueMissing
      ? "Please complete this field." : "Please check the value and format of this field.")));
  }, true);
  document.addEventListener("input", event => event.target.setCustomValidity?.(""));
  const message = value => value && typeof value === "object" && value.key
    ? t(value.key, Object.fromEntries(Object.entries(value.values || {}).map(([key, item]) =>
      [key, Array.isArray(item) ? item.map(message).join("; ") : message(item)]))) : value;
  return {t, set, change, ready, issue, error, date, known, message, missing, plural, Message, apply: staticText,
    get help() { return catalogs.get(language)?.help; }, get language() { return language; }};
})();
// Compatibility for existing station forms, maps and browser integrations.
window.stationI18n = window.appI18n;
