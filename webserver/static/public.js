"use strict";
let publicData, selectedPublic;
const publicMap = new InventoryMap(id => selectPublic(id));
const publicText = appI18n.set, publicT = appI18n.t;
const publicStatus = value => appI18n.known(value.replace(/^./, c => c.toUpperCase()));
const publicCoordinates = site => site.latitude + '°, ' + site.longitude + '°';
function selectPublic(id) {
  selectedPublic = id;
  const site = publicData.stations.find(row => row.id === id);
  publicText(document.querySelector('#public-detail'), () => publicT('{name} · {status} · {coordinates}', {
    name: site.name, status: publicStatus(site.status), coordinates: site.latitude === undefined
      ? publicT('Coordinates not released.') : publicCoordinates(site)
  }));
  const sites = publicData.stations.map(row => ({site_id: row.id, station_id: row.id, name: row.name,
    record_status: row.status, longitude: row.longitude ?? null, latitude: row.latitude ?? null}));
  publicMap.setData({sites, deployments: [], as_of_utc: new Date().toISOString()}, 'sites', id);
  publicText(document.querySelector('#map-summary'), () => appI18n.plural('{count} released location · select a marker for details.', '{count} released locations · select a marker for details.', sites.filter(row => row.longitude !== null).length));
}
function renderPublic() {
  if (!publicData) return;
  const body = document.querySelector('#public-stations tbody'); body.replaceChildren();
  for (const site of publicData.stations) {
    const row = document.createElement('tr'), cell = document.createElement('td'), link = document.createElement('button');
    link.type = 'button'; link.className = 'record-link'; link.textContent = site.name;
    link.addEventListener('click', () => selectPublic(site.id)); cell.append(link); row.append(cell);
    for (const text of [publicStatus(site.status), site.latitude === undefined ? publicT('Not released') : publicCoordinates(site)]) {
      const value = document.createElement('td'); publicText(value, text); row.append(value);
    }
    body.append(row);
  }
  if (publicData.stations.length) selectPublic(selectedPublic || publicData.stations[0].id);
  else {
    publicText(document.querySelector('#public-message'), publicT('No stations have been released for public access yet.'));
    document.querySelector('#public-message').hidden = false;
    publicText(document.querySelector('#map-summary'), publicT('No public locations.'));
  }
}
appI18n.ready.then(() => fetch('/api/public/stations')).then(async response => {
  const data = await response.json(); if (!response.ok) throw Error(data.error);
  publicData = data; renderPublic();
}).catch(error => {
  publicText(document.querySelector('#public-message'), appI18n.error(error.message));
  document.querySelector('#public-message').hidden = false;
});
document.addEventListener('station-language-change', renderPublic);
