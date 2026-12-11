"use strict";

const publicModelHelp = (() => {
  const dialog = document.getElementById("model-help-dialog");
  let activeTopic = "itzi", run;
  const catalog = () => appI18n.help?.public_model;
  function paragraphs(target, values) {
    target.replaceChildren(...values.map(value => {const node=document.createElement('p');node.textContent=value;return node;}));
  }
  function partitionGraphic(target) {
    const values=run?.rainfall_partition;
    if (!values || !(values.gross_rain_m3>0) || !Number.isFinite(values.infiltrated_m3) || !Number.isFinite(values.effective_rain_m3)) return;
    const figure=document.createElement('figure'), bar=document.createElement('div');bar.className='model-partition-bar';
    const loss=Math.max(0,Math.min(1,values.infiltrated_m3/values.gross_rain_m3));
    for (const [part,fraction] of [['loss',loss],['effective',1-loss]]) {const segment=document.createElement('span');segment.className=part;segment.style.width=(fraction*100)+'%';bar.append(segment);}
    const caption=document.createElement('figcaption');
    uiText(caption,()=>T('This run: {loss}% infiltration loss; {effective}% effective rainfall. This is a model partition, not a soil measurement.',{loss:fmt(loss*100,1),effective:fmt(values.effective_rain_m3/values.gross_rain_m3*100,1)}));
    figure.append(bar,caption);target.append(figure);
  }
  function renderTopic() {
    const topic=catalog()?.topics[activeTopic];if(!topic)return;
    document.getElementById('model-help-title').textContent=topic.title;
    const basic=document.getElementById('model-help-basic');paragraphs(basic,topic.basic);
    if (['rain','infiltration','budget'].includes(activeTopic)) partitionGraphic(basic);
    const detail=document.getElementById('model-help-detail');paragraphs(detail,topic.science);
    if (activeTopic==='itzi' && run?.software?.itzi) detail.append(make('p',()=>T('Saved Itzï version for this run: {version}',{version:run.software.itzi})));
    const sources=document.createElement('ul');sources.className='model-help-sources';
    for(const source of topic.sources){const row=document.createElement('li'),link=document.createElement('a');link.textContent=source.label;link.href=source.url;link.target='_blank';link.rel='noopener';row.append(link);sources.append(row);}
    detail.append(sources);
  }
  function open(topic) {
    activeTopic=topic;renderTopic();
    document.getElementById('model-help-science').open=false;
    if(!dialog.open)dialog.showModal();dialog.scrollTop=0;
  }
  function render() {
    const data=catalog();if(!data)return;
    document.querySelectorAll('[data-model-help]').forEach(button=>{
      const topic=data.topics[button.dataset.modelHelp];
      uiText(button,()=>T('Information: {topic}',{topic:topic.title}),'aria-label');
      button.title=topic.title;
    });
    if(dialog.open)renderTopic();
  }
  document.querySelectorAll('[data-model-help]').forEach(button=>button.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();open(button.dataset.modelHelp);}));
  document.getElementById('model-help-close').addEventListener('click',()=>dialog.close());
  document.querySelectorAll('[data-model-layer]').forEach(button=>button.addEventListener('click',()=>{
    document.dispatchEvent(new CustomEvent('model-layer-request',{detail:button.dataset.modelLayer}));
  }));
  document.addEventListener('station-language-change',render);
  appI18n.ready.then(render);
  return {update(value){
    run=value;
    document.querySelectorAll('[data-model-layer]').forEach(button=>{
      const mode=button.dataset.modelLayer;
      button.disabled=mode==='rain_gross'?!run.layers.rain_gross_hourly:mode==='rain_effective'?!run.layers.run_rain_hourly:mode==='water_depth'?!run.layers.water_depth:!run.layers.infiltration_total;
    });
    if(dialog.open)renderTopic();
  }};
})();
