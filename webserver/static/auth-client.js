"use strict";
const originalFetch = window.fetch.bind(window);
window.workspaceSession = originalFetch("/api/auth/me").then(async response => {
  if (!response.ok) { location.assign("/login?next=" + encodeURIComponent(location.pathname)); throw Error("Sign-in required."); }
  const user = await response.json();
  if (window.stationI18n) await window.stationI18n.ready;
  if (user.must_change) { location.assign("/login?next=" + encodeURIComponent(location.pathname)); throw Error("Password change required."); }
  const text = (node, value, attribute) => {
    if (window.stationI18n) stationI18n.set(node, stationI18n.t(value), attribute);
    else if (attribute) node.setAttribute(attribute, value); else node.textContent = value;
  };
  const navigation = document.createElement("nav"); navigation.className = "account-nav"; text(navigation, "Account", "aria-label");
  const identity = document.createElement("span"); identity.append(document.createTextNode(user.username + " · "));
  const role = document.createElement("span"); text(role, user.role.replace(/^./, c => c.toUpperCase())); identity.append(role); navigation.append(identity);
  const link = (label, href) => { const node = document.createElement("a"); text(node, label); node.href = href; navigation.append(node); };
  if (user.role === "admin") link("User accounts", "/accounts");
  if (user.role === "admin") link("Forecast settings", "/settings");
  if (user.role === "admin") link("Sign-in monitor", "/accounts#login-monitor");
  if (!document.querySelector('a[href="/help"]')) link("Documentation and help", "/help");
  link("Public view", "/public"); link("Password", "/login?next=" + encodeURIComponent(location.pathname) + "#change");
  const logout = document.createElement("button"); logout.type = "button"; text(logout, "Sign out");
  logout.addEventListener("click", async () => { const result = await workspaceFetch("/api/auth/logout", {method: "POST", body: "{}"}); if (result.ok) location.assign("/login"); });
  navigation.append(logout); document.querySelector(".bar-inner")?.append(navigation);
  return user;
});
window.workspaceSession.catch(() => {});
window.workspaceFetch = async (path, options = {}) => {
  const user = await window.workspaceSession;
  const headers = new Headers(options.headers || {});
  if (!["GET", "HEAD"].includes((options.method || "GET").toUpperCase())) {
    headers.set("Content-Type", "application/json"); headers.set("X-CSRF-Token", user.csrf);
  }
  const response = await originalFetch(path, {...options, headers});
  if (response.status === 401) location.assign("/login?next=" + encodeURIComponent(location.pathname));
  return response;
};
