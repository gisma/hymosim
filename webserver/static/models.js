"use strict";
const TOTAL_LABELS = {rain_gross_total: 'Gross rainfall · whole run (mm)', rain_effective_total: 'Effective rainfall · whole run (mm)', infiltration_total: 'Infiltrated amount · whole run (mm)'};
let runs = [], visibleRuns = [], current, selection = 0, rasterRevision = 0, playing = false, replayTimer;
const publicEndpoint = id => '/api/public/models/' + id;
async function modelRequest(path, binary = false) {
  const response = await fetch(path);
  if (!response.ok) throw Error('This public result is unavailable.');
  return binary ? new Float32Array(await response.arrayBuffer()) : response.json();
}
function showModelError(error) { uiText($('model-message'), appI18n.error(error.message)); $('model-message').hidden = false; }
const DEPTH_COLORS = [[0,[255,255,255,0]],[.001,[203,231,247,180]],[.01,[81,159,212,220]],[.1,[16,82,163,240]],[1,[62,16,115,255]]];
const FLOW_COLORS = [[0,[255,255,255,0]],[.001,[192,228,237,200]],[.01,[85,160,197,230]],[.1,[20,84,153,255]],[1,[64,23,117,255]]];
const resultMap = new MapView($('result-map'), {basemap:'osm', onClick: ([x,y]) => selectModelPoint(x,y)});
const kindLabel = run => T(run.quantity_type === 'forecast' ? 'Forecast' : 'Simulation');
function fillRuns() {
  const previous = $('result-run').value, chosen = visibleRuns.filter(row => row.case === $('result-case').value);
  $('result-run').replaceChildren(...chosen.map(run => option(() => kindLabel(run) + ' · ' + (MODEL[run.settings.model] || run.settings.model) + ' · ' + (run.start_utc || '—') + ' · ' + run.id.slice(0,8),run.id)));
  if (chosen.some(run => run.id === previous)) $('result-run').value = previous;
  if (chosen.length && current?.id !== $('result-run').value) openPublicModel($('result-run').value).catch(showModelError);
}
async function loadModels() {
  await appI18n.ready;
  const response = await modelRequest('/api/public/models'); runs = response.runs.filter(run => run.settings.model === 'itzi');
  const operation=response.operational || {};
  const statusMessages = {
    collecting: 'Forecast update in progress.',
    preparing: 'Forecast update in progress.',
    queued: 'Forecast update in progress.',
    modelling: 'Forecast update in progress.',
    ready: 'Weather forecast check completed.',
    blocked: 'Model preparation or execution is blocked. Check the last available result.',
  };
  uiText($('forecast-status'), () => {
    const parts = [T(statusMessages[operation.state] || 'No new operational forecast is available yet.')];
    if(operation.forecast_reference_time_utc)parts.push(T('Last checked weather run: {date}',{date:utc(operation.forecast_reference_time_utc)+' UTC'}));
    if(operation.below_rain_threshold)parts.push(T('Rain thresholds were not reached; this check started no new model run.'));
    for(const run of operation.latest_public_model_runs || [])parts.push(T('Latest public model result · {case}: weather run {issued}, valid {start} – {end}, status: {status}',{
      case:run.case.replace(/^station_/,''),issued:utc(run.forecast_reference_time_utc)+' UTC',
      start:utc(run.start_utc)+' UTC',end:utc(run.end_utc)+' UTC',status:T(run.status==='review'?'Review required':'Completed')}));
    if(!(operation.latest_public_model_runs || []).length)parts.push(T('No completed public forecast model result is available yet.'));
    return parts.join(' · ');
  });
  renderModelView();
  modelOverview.update(runs);
}
function renderModelView() {
  const latest = new Map();
  for(const row of runs.filter(row=>row.quantity_type==='forecast' && Date.parse(row.end_utc)>Date.now()).sort((a,b)=>String(b.input.forecast_reference_time_utc).localeCompare(String(a.input.forecast_reference_time_utc)))) if(!latest.has(row.case))latest.set(row.case,row);
  const forecast = $('result-view').value==='forecast';
  visibleRuns = forecast ? [...latest.values()] : runs.filter(row=>$('result-view').value==='all'||latest.get(row.case)?.id!==row.id).sort((a,b)=>(a.settings.model==='itzi'?0:1)-(b.settings.model==='itzi'?0:1) || String(b.updated_utc).localeCompare(String(a.updated_utc)));
  const previous=$('result-case').value, cases=[...new Set(visibleRuns.map(run=>run.case))];
  $('result-case').replaceChildren(...cases.map(caseId=>option(()=>visibleRuns.find(row=>row.case===caseId)?.catchment_name || T('Model catchment {case}',{case:caseId.replace(/^station_/,'')}),caseId)));
  if(cases.includes(previous))$('result-case').value=previous;
  uiText($('model-coverage'),()=>T('{count} public model runs. New completed eligible runs appear automatically.',{count:visibleRuns.length}));
  $('model-detail').hidden=!visibleRuns.length;
  $('model-message').hidden=!!visibleRuns.length;
  if(visibleRuns.length)fillRuns();
  else{stopReplay();uiText($('model-message'),T(forecast?'No operational forecast has completed yet. Past calculations are available separately.':'No public model results are available yet.'));$('result-run').replaceChildren();current=null;}
}

async function openPublicModel(identifier) {
  stopReplay();
  const request = ++selection;
  const run = await modelRequest(publicEndpoint(identifier));
  if (request !== selection) return;
  current = run; $('model-message').hidden=true; $('model-detail').hidden=false;
  if(typeof publicModelHelp!=='undefined')publicModelHelp.update(run);
  configureSoilBackground(resultMap, run.grid, run.infiltration,
    key => modelRequest(publicEndpoint(run.id) + '/frame/' + key + '/0', true));
  renderInfiltration(run).catch(showModelError);
  uiText($('result-title'), () => kindLabel(run) + ' · ' + (MODEL[run.settings.model] || run.settings.model) + ' · ' + (run.catchment_name || run.case));
  uiText($('result-period'), () => T('Valid: {start} – {end}',{start:utc(run.start_utc),end:utc(run.end_utc)}) + ' UTC · ' + uiLabel(run.input.provider) + (run.input.forecast_reference_time_utc ? ' · '+T('Forecast issued: {date}',{date:utc(run.input.forecast_reference_time_utc) + ' UTC'}) : ''));
  uiText($('result-assumptions'), () => run.settings.infiltration_method==='green_ampt' ? T('Spatial Green-Ampt infiltration from soil and land cover; initial soil moisture estimated from field capacity.') : T('Infiltration: {rate} mm/h. See the run settings for the calculation assumptions.',{rate:run.settings.infiltration ?? 0}));
  $('result-review').hidden = run.checks_passed && run.status === 'completed' && !run.experimental;
  uiText($('result-review'), T(run.experimental ? 'Experimental forecast with provisional soil parameters and assumed initial moisture. Field validation is pending.' : 'Result requires review. A completed calculation does not establish agreement with field observations.'));
  const budget=$('result-budget');budget.replaceChildren();
  for(const [key,name]of [['expected_rain_m3',run.settings.infiltration_method==='green_ampt'?'Effective rainfall (m³)':'Rain (m³)'],['outflow_m3','Outflow (m³)'],['stored_m3','Stored at end (m³)'],['residual_m3','Residual']])budget.append(make('dt',T(name)),make('dd',()=>fmt(run.summary[key],2)));
  $('result-json').href=publicEndpoint(identifier)+'/download/summary';$('result-csv').href=publicEndpoint(identifier)+'/download/outlet';
  const layer=$('result-layer');layer.replaceChildren();
  const group = label => {const node=make('optgroup');uiText(node,()=>T(label),'label');layer.append(node);return node;};
  const temporal=group('Time-dependent results · selected display interval');
  for(const [key,name]of [['water_depth','Water depth at time'],['rain_gross','Gross precipitation · interval sum (mm)'],['rain_effective',run.settings.infiltration_method==='green_ampt'?'Effective rainfall · interval sum (mm)':'Rainfall input · interval sum (mm)'],['flow_east','Eastward cell-edge flow'],['flow_south','Southward cell-edge flow']]) {
    const available=key==='rain_gross'?run.layers.rain_gross_hourly:key==='rain_effective'?run.layers.run_rain_hourly:run.layers[key];
    if(available)temporal.append(option(T(name),key));
  }
  const totals=group('Static results · whole run');
  if(run.has_maximum)totals.append(option(T('Maximum water depth'),'maximum'));
  for(const [key,name]of Object.entries(TOTAL_LABELS))if(run.layers[key])totals.append(option(T(key==='rain_effective_total'&&run.settings.infiltration_method!=='green_ampt'?'Rainfall input · whole run (mm)':name),key));
  for(const node of [...layer.children])if(!node.children.length)node.remove();
  if(run.layers.rain_gross_hourly)layer.value='rain_gross';
  else if(run.has_maximum)layer.value='maximum';
  const partition=run.rainfall_partition || {};
  for(const [key,name]of [['gross_rain_m3','Gross rain'],['infiltrated_m3','Infiltration loss']])if(partition[key]!==undefined&&partition[key]!==null)budget.append(make('dt',()=>T(name)+' (m³)'),make('dd',()=>fmt(partition[key],2)));
  $('result-check-detail').hidden=run.status!=='review';
  uiText($('result-check-detail'),()=>T(!run.outlet_passed_water
    ?'The model recorded no discharge at its outlet. A closed water balance does not establish that the outlet is connected correctly; zero discharge can also occur under low effective rainfall.'
    :'Inspect the numerical water balance and rainfall checks before using this result.'));
  $('result-time').value=0;
  await showPublicFrame();
  try {const flow=await modelRequest(publicEndpoint(identifier)+'/outlet');if(request!==selection)return;
    chart($('result-flow'),[{x:flow.seconds.map(v=>v/3600),y:flow.discharge_m3s,color:'#126dc2'}],{ytitle:T('Simulated outlet discharge (m³/s)'),xlabel:v=>fmt(v,1)+' h'});
  }catch(error){chart($('result-flow'),[],{empty:T('No outlet record for this run')});}
}
async function renderInfiltration(run) {
  const info = run.infiltration;
  $("infiltration-card").hidden = !info;
  if (!info) return;
  infiltrationTable($("infiltration-table"), info.parameters);
}

function publicFrames(run, mode) {
  const minutes=Number($('result-resolution').value),suffix={15:'15min',30:'30min',60:'hourly',1440:'24h'}[minutes];
  const rain=mode==='rain_gross'||mode==='rain_effective';
  const key=rain?(mode==='rain_gross'?'rain_gross_':'run_rain_')+suffix:mode;
  const meta=run.layers[key];
  const indices=meta?meta.times.flatMap((time,index)=>{const date=new Date(time);return rain||index===0||index===meta.times.length-1||((date.getUTCHours()*60+date.getUTCMinutes())%minutes===0&&date.getUTCSeconds()===0)?[index]:[];}):[];
  return {key,meta,indices,rain};
}
async function showPublicFrame(){
  if(!current)return;const request=++rasterRevision,run=current,mode=$('result-layer').value;
  if(!mode){resultMap.raster=null;resultMap.draw();return;}
  const displayInterval=$('result-resolution').value;
  if(resultMap.displayMode!==mode || resultMap.displayRun!==run.id || resultMap.displayInterval!==displayInterval){
    resultMap.raster=null;resultMap.draw();$('result-scale').replaceChildren();
    uiText($('result-time-label'),T('Loading selected layer…'));uiText($('result-layer-note'),T('Loading selected layer…'));
  }
  Object.assign(resultMap,{displayMode:mode,displayRun:run.id,displayInterval});
  const fixed=mode==='maximum'||Object.hasOwn(TOTAL_LABELS,mode);
  $('result-time').disabled=$('result-play').disabled=$('result-resolution').disabled=fixed;
  $('result-speed').disabled=fixed;
  if(fixed)stopReplay();
  const {key,meta,indices,rain}=publicFrames(run,mode);
  if(!fixed&&(!meta||!indices.length)){
    stopReplay();$('result-time').disabled=$('result-play').disabled=true;
    resultMap.raster=null;resultMap.draw();$('result-scale').replaceChildren();
    uiText($('result-time-label'),T('This output interval has not been prepared for this run.'));
    uiText($('result-layer-note'),T('This output interval has not been prepared for this run.'));return;
  }
  $('result-time').max=fixed?0:indices.length-1;
  const position=Math.min(Number($('result-time').value),indices.length-1),index=fixed?0:indices[position];
  const values=await modelRequest(publicEndpoint(run.id)+'/frame/'+key+'/'+index,true);
  if(request!==rasterRevision)return;
  let stops=key.startsWith('flow_')?FLOW_COLORS:DEPTH_COLORS,unit=mode==='maximum'?'m':meta.unit,label=T('Results');
  if(rain){const reference=run.layers[key.replace('run_rain_','rain_gross_')]||meta,maximum=Math.max(.1,reference.range?.[1]||5);stops=[[0,[240,248,255,0]],[maximum*.25,[119,184,227,160]],[maximum*.6,[31,102,171,220]],[maximum,[76,24,124,245]]];label=mode==='rain_gross'?T('Gross precipitation'):run.settings.infiltration_method==='green_ampt'?T('Effective rainfall'):T('Rainfall input');}
  else if(Object.hasOwn(TOTAL_LABELS,mode)){
    const maximum=Math.max(1,meta.range?.[1]||1);stops=[[0,[238,249,246,245]],[maximum/2,[74,173,168,255]],[maximum,[11,80,107,255]]];
    label=T(mode==='rain_effective_total'&&run.settings.infiltration_method!=='green_ampt'?'Rainfall input · whole run (mm)':TOTAL_LABELS[mode]);
  }
  resultMap.setRaster(run.grid,values,ramp(stops),unit);scaleBar($('result-scale'),stops,unit,label);
  uiText($('result-time-label'),()=>mode==='maximum'?T('Maximum water depth'):fixed
    ?T('Whole run: {start} – {end} UTC',{start:utc(meta.start_utc),end:utc(meta.end_utc)})
    :rain&&meta.bounds?T('{start} – {end} UTC · interval sum (mm)',{start:utc(meta.bounds[index][0]),end:utc(meta.bounds[index][1])}):appI18n.date(meta.times[index],'instant'));
  uiText($('result-layer-note'),()=>mode==='infiltration_total'
    ?T('Modelled infiltration loss per cell, summed over the entire selected run. Static map in mm; not conductivity or observed soil moisture.')
    :fixed?T('Static results cover the whole selected run and do not change with the display interval.')
    :rain?mode==='rain_gross'
      ?T('Gross precipitation before infiltration losses. Values are sums over the displayed UTC interval, in mm. Partial first and last intervals are included.')
      :run.settings.infiltration_method==='green_ampt'
        ?T('Effective rainfall after Green-Ampt losses, supplied to Itzï. Values are sums over the displayed UTC interval, in mm. This is not gross precipitation.')
        :T('Rainfall supplied to Itzï before any constant infiltration loss. Values are sums over the displayed UTC interval, in mm.')
    :T('Instantaneous model result at the displayed time; not an interval sum or mean. Display steps do not change the solver or stored five-minute results. Short peaks can lie between displayed times.'));
}
async function selectModelPoint(x,y){
  if(!current)return;const run=current,g=run.grid,row=Math.floor((g.north-y)/g.step),column=Math.floor((x-g.west)/g.step);
  if(row<0||column<0||row>=g.height||column>=g.width)return;
  try{const data=await modelRequest(publicEndpoint(run.id)+'/point?row='+row+'&column='+column);if(current.id!==run.id)return;
    uiText($('result-point'),T('Calculation cell {row}/{column}',{row,column}));const depth=data.layers.water_depth;
    chart($('result-point-depth'),depth?[{x:depth.times.map(Date.parse),y:depth.values,color:'#126dc2'}]:[],{xlabel:dateLabel,ytitle:T('Water depth (m)')});
  }catch(error){showModelError(error);}
}
// Static prepared results share one CRS and colour scale; no model inputs are changed.
const modelOverview = (() => {
  let records = [], selected = new Set(), mode = 'latest', revision = 0, entries = [], comparisonMaps = [];
  const colours = PALETTE;
  const layers = {maximum:'Maximum water depth',rain_gross_total:'Gross precipitation · whole run (mm)',rain_effective_total:'Effective rainfall · whole run (mm)',infiltration_total:'Infiltration · whole run (mm)'};
  const title = run => (run.catchment_name || run.case) + ' · ' + run.id.slice(0,8);
  const stamp = run => run.input.forecast_reference_time_utc || run.updated_utc || '';
  const map = new MapView($('overview-map'), {basemap:'osm',overlay:drawOverview,onClick:point=>{
    const hit=[...entries].reverse().find(entry=>contains(entry.detail,point));
    if(hit)focusRun(hit.detail);
  }});
  function latestIds(){const found=new Map();for(const run of [...records].sort((a,b)=>stamp(b).localeCompare(stamp(a))))if(!found.has(run.case))found.set(run.case,run.id);return new Set(found.values());}
  function focusRun(run){
    $('result-view').value='all';renderModelView();$('result-case').value=run.case;fillRuns();$('result-run').value=run.id;
    openPublicModel(run.id).catch(showModelError);$('model-detail').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function rings(detail){const g=detail.catchment_geometry;return g?.type==='Polygon'?[g.coordinates]:g?.type==='MultiPolygon'?g.coordinates:[];}
  function inside(ring,[x,y]){let yes=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const [xi,yi]=ring[i],[xj,yj]=ring[j];if((yi>y)!==(yj>y)&&x<(xj-xi)*(y-yi)/(yj-yi)+xi)yes=!yes;}return yes;}
  function contains(detail,point){return rings(detail).some(polygon=>inside(polygon[0],point)&&!polygon.slice(1).some(ring=>inside(ring,point)));}
  function outline(ctx,view,entry,index,fill=false){
    ctx.save();ctx.globalAlpha=1;ctx.strokeStyle=colours[index%colours.length];ctx.lineWidth=2;
    for(const polygon of rings(entry.detail)){
      ctx.beginPath();for(const ring of polygon)ring.forEach(([x,y],i)=>{i?ctx.lineTo(view.sx(x),view.sy(y)):ctx.moveTo(view.sx(x),view.sy(y));});
      ctx.closePath();if(fill){ctx.fillStyle=colours[index%colours.length]+'12';ctx.fill('evenodd');}else ctx.stroke();
    }
    ctx.restore();
  }
  function drawOverview(ctx,view){
    entries.forEach((entry,index)=>outline(ctx,view,entry,index,true));
    for(const entry of entries)if(entry.off){const g=entry.detail.grid;ctx.imageSmoothingEnabled=false;ctx.drawImage(entry.off,view.sx(g.west),view.sy(g.north),g.width*g.step*view.scale(),g.height*g.step*view.scale());}
    entries.forEach((entry,index)=>outline(ctx,view,entry,index));
  }
  function choices(){
    const box=$('overview-runs');box.replaceChildren();
    for(const run of records){
      const label=make('label'),check=make('input');check.type='checkbox';check.value=run.id;check.checked=selected.has(run.id);
      check.addEventListener('change',()=>{mode='custom';check.checked?selected.add(run.id):selected.delete(run.id);render().catch(failed);});
      label.append(check,make('span',()=>title(run)+' · '+T(run.quantity_type==='forecast'?'Forecast issued: {date}':'Updated: {date}',{date:utc(stamp(run))+' UTC'})+' · '+T(run.status==='review'?'Review required':'Completed')));box.append(label);
    }
  }
  function failed(error){uiText($('overview-status'),T('The overview could not load every selected result. Reload or choose fewer runs.'));console.error(error);}
  async function render(){
    const request=++revision,key=$('overview-layer').value,chosen=records.filter(run=>selected.has(run.id));
    for(const previous of comparisonMaps)previous.dispose();comparisonMaps=[];$('overview-comparison').replaceChildren();
    entries=[];map.raster=null;map.bounds=null;map.draw();
    $('overview-card').hidden=!records.length;
    if(!chosen.length){uiText($('overview-status'),T('Select at least one public model run.'));return;}
    uiText($('overview-status'),T('Loading selected layer…'));
    const loaded=[],errors=[];
    // Sequential reads limit simultaneous decompression and allow selection cancellation.
    for(const run of chosen){
      if(request!==revision)return;
      try{
        const detail=await modelRequest(publicEndpoint(run.id));
        let values=null;
        if(key==='maximum'?detail.has_maximum:detail.layers[key])values=await modelRequest(publicEndpoint(run.id)+'/frame/'+key+'/0',true);
        if(request!==revision)return;
        loaded.push({detail,values});
      }catch(error){errors.push(run.id);}
    }
    if(request!==revision)return;
    entries=loaded;
    if(!loaded.length){failed(Error('No selected result loaded'));return;}
    let maximum=key==='maximum'?1:1;
    if(key!=='maximum')for(const entry of entries)if(entry.values)for(const value of entry.values)if(Number.isFinite(value)&&value!==-9999)maximum=Math.max(maximum,value);
    const stops=key==='maximum'?DEPTH_COLORS:[[0,[238,249,246,245]],[maximum/2,[74,173,168,255]],[maximum,[11,80,107,255]]];
    const colour=ramp(stops),unit=key==='maximum'?'m':'mm';
    const bounds=entries.map(({detail:{grid:g}})=>[g.west,g.north-g.height*g.step,g.west+g.width*g.step,g.north]);
    const union=[Math.min(...bounds.map(b=>b[0])),Math.min(...bounds.map(b=>b[1])),Math.max(...bounds.map(b=>b[2])),Math.max(...bounds.map(b=>b[3]))];
    for(const entry of entries)if(entry.values)entry.off=rasterImage(entry.detail.grid,entry.values,colour);
    map.setBounds(union);scaleBar($('overview-scale'),stops,unit,T(layers[key]));
    const legend=$('overview-legend');legend.replaceChildren();
    entries.forEach((entry,index)=>{
      const run=entry.detail,row=make('div',undefined,'overview-run'),marker=make('span','●');marker.style.color=colours[index%colours.length];
      const button=make('button',()=>title(run),'button secondary');button.type='button';button.addEventListener('click',()=>focusRun(run));
      const info=make('span',()=>T('Whole run: {start} – {end} UTC',{start:utc(run.start_utc),end:utc(run.end_utc)})+' · '+T(run.status==='review'?'Review required':'Completed')+(run.input.forecast_reference_time_utc?' · '+T('Forecast issued: {date}',{date:utc(run.input.forecast_reference_time_utc)+' UTC'}):''));
      row.append(marker,button,info);
      if(!entry.values)row.append(make('strong',T('This layer is unavailable for this run.')));
      if(!run.catchment_geometry)row.append(make('span',T('Catchment outline unavailable.')));
      legend.append(row);
      if($('overview-layout').value!=='comparison')return;
      const card=make('section',undefined,'overview-comparison-card');card.append(make('h3',()=>title(run)),make('p',()=>T('Whole run: {start} – {end} UTC',{start:utc(run.start_utc),end:utc(run.end_utc)})));
      const box=make('div',undefined,'mapbox'),canvas=make('canvas');canvas.width=1000;canvas.height=520;uiText(canvas,()=>title(run),'aria-label');box.append(canvas,make('div',undefined,'maptip'));card.append(box);$('overview-comparison').append(card);
      const view=new MapView(canvas,{basemap:'osm',overlay:(ctx,v)=>outline(ctx,v,entry,index),onClick:()=>focusRun(run)});
      if(entry.values)view.setRaster(run.grid,entry.values,colour,unit);else card.append(make('p',T('This layer is unavailable for this run.')));
      view.setBounds(union);comparisonMaps.push(view);
    });
    for(const view of comparisonMaps)view.opts.onViewChange=source=>{for(const other of comparisonMaps)if(other!==source){other.k=source.k;other.ox=source.ox;other.oy=source.oy;other.draw();}};
    $('overview-shared').hidden=$('overview-layout').value==='comparison';
    $('overview-comparison').hidden=$('overview-layout').value!=='comparison';
    uiText($('overview-status'),()=>T('{count} selected runs · static whole-run results · shared colour scale.',{count:entries.length})+(errors.length?' '+T('Some selected results are unavailable.') :''));
  }
  $('overview-latest').addEventListener('click',()=>{mode='latest';selected=latestIds();choices();render().catch(failed);});
  $('overview-all').addEventListener('click',()=>{mode='all';selected=new Set(records.map(run=>run.id));$('overview-layout').value='comparison';choices();render().catch(failed);});
  $('overview-layer').addEventListener('change',()=>render().catch(failed));
  $('overview-layout').addEventListener('change',()=>render().catch(failed));
  return {update(next){records=next;if(mode==='latest')selected=latestIds();else if(mode==='all')selected=new Set(records.map(run=>run.id));else selected=new Set([...selected].filter(id=>records.some(run=>run.id===id)));choices();render().catch(failed);}};
})();

$('result-view').value = ['history','all'].includes(new URLSearchParams(location.search).get('view')) ? new URLSearchParams(location.search).get('view') : 'forecast';
$('result-view').addEventListener('change',()=>{const url=new URL(location.href);url.searchParams.set('view',$('result-view').value);history.replaceState(null,'',url);renderModelView();});
setInterval(()=>{if(!document.hidden)loadModels().catch(showModelError);},60000);
$('result-case').addEventListener('change',fillRuns);
$('result-run').addEventListener('change',()=>openPublicModel($('result-run').value).catch(showModelError));
$('result-layer').addEventListener('change',()=>{stopReplay();$('result-time').value=0;showPublicFrame().catch(showModelError);});
document.addEventListener('model-layer-request',event=>{
  if(![...$('result-layer').options].some(option=>option.value===event.detail))return;
  $('result-layer').value=event.detail;stopReplay();$('result-time').value=0;
  showPublicFrame().catch(showModelError);$('result-layer').scrollIntoView({behavior:'smooth',block:'center'});
});
$('result-resolution').addEventListener('change',()=>{stopReplay();$('result-time').value=0;showPublicFrame().catch(showModelError);});
$('result-time').addEventListener('input',()=>showPublicFrame().catch(showModelError));
$('result-refresh').addEventListener('click',()=>loadModels().catch(showModelError));
loadModels().catch(showModelError);

function stopReplay(){playing=false;clearTimeout(replayTimer);uiText($('result-play'),T('Play replay'));}
async function advanceReplay(){
  if(!playing||!current)return;
  try{await showPublicFrame();}catch(error){stopReplay();showModelError(error);return;}
  if(!playing)return;
  const slider=$('result-time');
  if(Number(slider.value)>=Number(slider.max)){stopReplay();return;}
  replayTimer=setTimeout(()=>{slider.value=Number(slider.value)+1;advanceReplay();},1000/Number($('result-speed').value));
}
$('result-play').addEventListener('click',()=>{
  if(playing){stopReplay();return;}
  if(!current)return;
  if($('result-time').disabled)return;
  if(!$('result-layer').value)return;
  if(Number($('result-time').value)>=Number($('result-time').max))$('result-time').value=0;
  playing=true;uiText($('result-play'),T('Pause replay'));advanceReplay();
});
