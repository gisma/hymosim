"use strict";
const {t} = stationI18n;
let editingAccount = null, accountUsers = [], activity = null, beforeEvent = null, activityRequest = 0;
const accountForm = document.querySelector("#account-form"), accountMessage = document.querySelector("#account-message");
const setText = (node, value) => stationI18n.set(node, value);
const roleLabel = role => t(role.replace(/^./, c => c.toUpperCase()));
function dateText(value) {
  if (!value) return String(t("Not recorded"));
  return new Intl.DateTimeFormat(stationI18n.language, {year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: "Europe/Berlin", timeZoneName: "short"}).format(new Date(value));
}
function cell(value) { const node = document.createElement("td"); setText(node, value); return node; }
function renderAccounts() {
  const body = document.querySelector("#account-table tbody"); body.replaceChildren();
  for (const user of accountUsers) {
    const row = document.createElement("tr");
    row.append(cell(user.username), cell(roleLabel(user.role)), cell(t(user.active ? "Yes" : "No")), cell(dateText(user.last_login_utc)));
    const action = document.createElement("td"), edit = document.createElement("button"); edit.className = "text-button"; setText(edit, t("Edit"));
    edit.addEventListener("click", () => {
      editingAccount = user.username; accountForm.elements.username.value = user.username; accountForm.elements.username.readOnly = true;
      accountForm.elements.role.value = user.role; accountForm.elements.active.checked = Boolean(user.active);
      accountForm.elements.password.value = ""; accountForm.elements.password.required = false;
      setText(document.querySelector("#account-form-title"), t("Edit account: {username}", {username: user.username}));
    });
    const remove = document.createElement("button"); remove.className = "text-button"; setText(remove, t("Delete"));
    remove.addEventListener("click", () => deleteAccount(user));
    action.append(edit, document.createTextNode(" · "), remove); row.append(action); body.append(row);
  }
}
async function refreshAccounts() {
  const response = await workspaceFetch("/api/accounts"), data = await response.json();
  if (!response.ok) throw Error(data.error);
  accountUsers = data.users; renderAccounts();
  const chooser = document.querySelector("#activity-user"), selection = chooser.value;
  chooser.replaceChildren(new Option(String(t("All accounts")), ""), ...accountUsers.map(user => new Option(user.username, user.username)));
  chooser.value = selection;
}
function renderActivity() {
  if (!activity) return;
  const chooser = document.querySelector("#activity-user"), selection = chooser.value;
  chooser.replaceChildren(new Option(String(t("All accounts")), ""), ...activity.usernames.map(username => new Option(username, username)));
  chooser.value = selection;
  setText(document.querySelector("#activity-coverage"), t("Recording since {date}. Earlier sign-ins were not recorded. Times are shown for Europe/Berlin.", {date: dateText(activity.recording_since_utc)}));
  const body = document.querySelector("#activity-table tbody"); body.replaceChildren();
  for (const event of activity.events) {
    const row = document.createElement("tr"), timeCell = document.createElement("td"), time = document.createElement("time");
    time.dateTime = event.time_utc; time.title = event.time_utc; time.textContent = dateText(event.time_utc); timeCell.append(time);
    row.append(cell(event.username), timeCell, cell(roleLabel(event.role)), cell(t(event.kind === "login" ? "Signed in" : "Session renewed after password change")));
    body.append(row);
  }
  document.querySelector("#activity-empty").hidden = activity.events.length > 0;
  document.querySelector("#activity-older").disabled = activity.next_before === null;
}
async function deleteAccount(user) {
  const dialog = document.querySelector('#delete-account-dialog');
  setText(document.querySelector('#delete-account-description'), t('Delete account {username}?', {username: user.username}));
  dialog.returnValue = ''; dialog.showModal();
  await new Promise(resolve => dialog.addEventListener('close', resolve, {once: true}));
  if (dialog.returnValue !== 'delete') return;
  try {
    const response = await workspaceFetch('/api/accounts/delete', {method: 'POST', body: JSON.stringify({username: user.username})});
    const result = await response.json(); if (!response.ok) throw Error(result.error);
    if ((await workspaceSession).username === user.username) { location.assign('/login'); return; }
    if (editingAccount === user.username) document.querySelector('#new-account').click();
    setText(accountMessage, t('Account deleted.')); accountMessage.className = 'message'; accountMessage.hidden = false;
    await refreshAccounts(); await refreshActivity();
  } catch (error) { setText(accountMessage, stationI18n.error(error.message)); accountMessage.className = 'message error'; accountMessage.hidden = false; }
}
async function refreshActivity(reset = true) {
  if (reset) beforeEvent = null;
  const revision = ++activityRequest, query = new URLSearchParams(), chooser = document.querySelector("#activity-user");
  if (chooser.value) query.set("username", chooser.value);
  if (beforeEvent !== null) query.set("before", beforeEvent);
  const refresh = document.querySelector("#activity-refresh"), older = document.querySelector("#activity-older"), error = document.querySelector("#activity-error");
  refresh.disabled = true; older.disabled = true; error.hidden = true;
  try {
    const response = await workspaceFetch("/api/accounts/activity?" + query), value = await response.json();
    if (!response.ok) throw Error(value.error);
    if (revision !== activityRequest) return;
    activity = value; renderActivity();
  } catch (failure) {
    if (revision !== activityRequest) return;
    setText(error, stationI18n.error(failure.message)); error.hidden = false;
  } finally { if (revision === activityRequest) refresh.disabled = false; }
}
accountForm.addEventListener("submit", async event => {
  event.preventDefault(); const button = accountForm.querySelector('[type="submit"]'); button.disabled = true;
  try {
    const values = Object.fromEntries(new FormData(accountForm)); values.active = accountForm.elements.active.checked;
    if (!values.password) delete values.password;
    const response = await workspaceFetch('/api/accounts/' + (editingAccount ? 'update' : 'add'), {method: 'POST', body: JSON.stringify(values)});
    const result = await response.json(); if (!response.ok) throw Error(result.error);
    setText(accountMessage, t('Account saved.')); accountMessage.className = 'message'; accountMessage.hidden = false;
    document.querySelector('#new-account').click(); await refreshAccounts();
  } catch (error) { setText(accountMessage, stationI18n.error(error.message)); accountMessage.className = 'message error'; accountMessage.hidden = false; }
  finally { button.disabled = false; }
});
document.querySelector('#new-account').addEventListener('click', () => {
  editingAccount = null; accountForm.reset(); accountForm.elements.username.readOnly = false; accountForm.elements.password.required = true;
  setText(document.querySelector('#account-form-title'), t('Add account'));
});
document.querySelector('#activity-refresh').addEventListener('click', () => {
  refreshAccounts().then(() => refreshActivity()).catch(error => {
    const node = document.querySelector('#activity-error'); setText(node, stationI18n.error(error.message)); node.hidden = false;
  });
});
document.querySelector('#activity-user').addEventListener('change', () => refreshActivity());
document.querySelector('#activity-older').addEventListener('click', () => { beforeEvent = activity.next_before; refreshActivity(false); });
document.addEventListener('station-language-change', () => {
  setText(document.querySelector('#activity-user').options[0], t('All accounts'));
  renderAccounts(); renderActivity();
});
(async () => {
  await stationI18n.ready; await workspaceSession; await refreshAccounts(); await refreshActivity();
  accountForm.dataset.ready = 'true';
})().catch(error => { setText(accountMessage, stationI18n.error(error.message)); accountMessage.hidden = false; });
