"use strict";
const loginText = appI18n.set, loginT = appI18n.t;
let loginUser;
const nextURL = new URL(new URLSearchParams(location.search).get("next") || "/stations", location.origin);
const nextPath = nextURL.origin === location.origin && nextURL.pathname !== "/login" ? nextURL.pathname + nextURL.search + (nextURL.hash || (location.hash !== "#change" ? location.hash : "")) : "/stations";
const errorNode = document.querySelector("#login-error");
async function authRequest(path, body) {
  const headers = {"Content-Type": "application/json"};
  if (loginUser) headers["X-CSRF-Token"] = loginUser.csrf;
  const response = await fetch(path, {method: "POST", headers, body: JSON.stringify(body)});
  const value = await response.json(); if (!response.ok) throw Error(value.error || "Sign-in failed."); return value;
}
function showPasswordForm(user) {
  loginUser = user;
  document.querySelector("#login-form").hidden = true; document.querySelector("#password-form").hidden = false;
  loginText(document.querySelector("#login-title"), loginT("Change password"));
  loginText(document.querySelector("#login-description"), user.must_change ? loginT("Choose your own password before using the workspace.") : loginT("Change the password for {username}.", {username: user.username}));
}
document.querySelector("#login-form").addEventListener("submit", async event => {
  event.preventDefault(); errorNode.hidden = true;
  const button = event.currentTarget.querySelector("button"); button.disabled = true;
  try {
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const user = await authRequest("/api/auth/login", values);
    if (user.must_change) {
      showPasswordForm(user); document.querySelector('[name="current_password"]').value = values.password;
      event.target.reset(); document.querySelector('[name="new_password"]').focus();
    } else location.assign(nextPath);
  } catch (error) { loginText(errorNode, appI18n.error(error.message)); errorNode.hidden = false; }
  finally { button.disabled = false; }
});
document.querySelector("#password-form").addEventListener("submit", async event => {
  event.preventDefault(); errorNode.hidden = true;
  const values = Object.fromEntries(new FormData(event.currentTarget));
  const button = event.currentTarget.querySelector("button"); button.disabled = true;
  try {
    if (values.new_password !== values.repeat_password) throw Error("The new passwords do not match.");
    delete values.repeat_password; await authRequest("/api/auth/change-password", values); location.assign(nextPath);
  } catch (error) { loginText(errorNode, appI18n.error(error.message)); errorNode.hidden = false; }
  finally { button.disabled = false; }
});
appI18n.ready.then(() => fetch("/api/auth/me")).then(async response => {
  if (response.ok) { const user = await response.json(); if (user.must_change || location.hash === "#change") showPasswordForm(user); else location.assign(nextPath); }
}).catch(() => { loginText(errorNode, loginT("The workspace could not be reached.")); errorNode.hidden = false; });
appI18n.ready.then(() => {
  document.querySelector("#login-form").dataset.ready = "true";
  document.querySelector("#password-form").dataset.ready = "true";
});
