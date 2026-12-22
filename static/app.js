'use strict';

const json = (id) => {
  const element = document.getElementById(id);
  return element ? JSON.parse(element.textContent) : null;
};

function lineChart(id, values, color, format, labels = [], series2 = null) {
  const canvas = document.getElementById(id);
  if (!canvas) return;
  const draw = () => {
    const ratio = window.devicePixelRatio || 1;
    const width = Math.max(100, canvas.clientWidth), height = Math.max(90, canvas.clientHeight);
    canvas.width = width * ratio; canvas.height = height * ratio;
    const ctx = canvas.getContext('2d'); ctx.scale(ratio, ratio);
    const padding = {left:42, right:series2 ? 42 : 12, top:14, bottom:24};
    const plotW = width-padding.left-padding.right, plotH=height-padding.top-padding.bottom;
    const range = (data) => {
      const finite = data.filter(v => typeof v === 'number' && Number.isFinite(v));
      if (!finite.length) return null;
      const low = Math.min(...finite), high = Math.max(...finite), margin = Math.max((high-low)*.12,1);
      return [low-margin, high+margin];
    };
    const r = range(values);
    ctx.font = '11px Segoe UI, sans-serif'; ctx.fillStyle = '#687486';
    if (!r) { ctx.textAlign='center';ctx.fillText('Données encore indisponibles',width/2,height/2);return; }
    for (let i=0;i<5;i++) {
      const y=padding.top+plotH*i/4;
      ctx.strokeStyle='#e2e7ec';ctx.beginPath();ctx.moveTo(padding.left,y);ctx.lineTo(width-padding.right,y);ctx.stroke();
      ctx.textAlign='right';ctx.fillStyle='#687486';ctx.fillText(format(r[1]-(r[1]-r[0])*i/4),padding.left-6,y+4);
    }
    const x = (index,array) => padding.left+plotW*(array.length===1?.5:index/(array.length-1));
    const y = (v,range) => padding.top+plotH*(range[1]-v)/(range[1]-range[0]);
    function series(data, limits, tone) {
      if (!limits) return;
      ctx.strokeStyle=tone;ctx.fillStyle=tone;ctx.lineWidth=2.3;ctx.lineJoin='round';ctx.lineCap='round';ctx.beginPath();let started=false;
      data.forEach((v,i)=>{ if(typeof v!=='number'||!Number.isFinite(v)){started=false;return;}if(started)ctx.lineTo(x(i,data),y(v,limits));else{ctx.moveTo(x(i,data),y(v,limits));started=true;} });ctx.stroke();
      if(data.length<16)data.forEach((v,i)=>{if(typeof v==='number'&&Number.isFinite(v)){ctx.beginPath();ctx.arc(x(i,data),y(v,limits),3.6,0,Math.PI*2);ctx.fill();}});
    }
    series(values,r,color);
    if(series2){const limits=range(series2.data);series(series2.data,limits,series2.color);if(limits){ctx.textAlign='left';ctx.fillStyle=series2.color;for(let i=0;i<5;i++){ctx.fillText(series2.format(limits[1]-(limits[1]-limits[0])*i/4),width-padding.right+5,padding.top+plotH*i/4+4);}}}
    if(labels.length){ctx.textAlign='center';ctx.fillStyle='#687486';const step=Math.max(1,Math.ceil(labels.length/5));labels.forEach((label,i)=>{if(i%step===0||i===labels.length-1)ctx.fillText(label,x(i,labels),height-4);});}
  };
  draw();new ResizeObserver(draw).observe(canvas.parentElement);
}

const runs = json('run-chart-data');
const paceLabel = seconds => {const t=Math.max(0,Math.round(seconds));return `${Math.floor(t/60)}:${String(t%60).padStart(2,'0')}`;};
if(runs){const data=[...runs].reverse();lineChart('pace-chart',data.map(([,r])=>r.km&&r.minutes?r.minutes*60/r.km:null),'#8fcb12',paceLabel,data.map(([,r])=>r.date.slice(5,10).split('-').reverse().join('/')));}

const routes = json('map-data');
const mapElement = document.getElementById('activity-map');
if (mapElement && routes && typeof L !== 'undefined') {
  const map = L.map(mapElement,{zoomControl:true,attributionControl:true});
  const bounds = L.latLngBounds([]);
  const normalLayer=L.layerGroup().addTo(map);
  routes.forEach(route => {
    route.segments.forEach(segment => {
      if (segment.length<2) return;
      const points=segment.map(p=>[p[0],p[1]]);
      const line=L.polyline(points,{color:route.color,weight:6,opacity:.9,lineJoin:'round'}).addTo(normalLayer);
      const tooltip=document.createElement('span');tooltip.textContent=route.label;line.bindTooltip(tooltip,{sticky:true});
      bounds.extend(line.getBounds());
      if(route.pins){L.circleMarker(points[0],{radius:8,color:'white',weight:2,fillColor:'#147dff',fillOpacity:1}).addTo(normalLayer).bindTooltip('Départ');L.circleMarker(points[points.length-1],{radius:8,color:'white',weight:2,fillColor:'#ef4444',fillOpacity:1}).addTo(normalLayer).bindTooltip('Arrivée');}
    });
  });
  if(bounds.isValid())map.fitBounds(bounds,{padding:[35,35],maxZoom:17});else map.setView([48.1,-3.3],8);
  let tiles=null;const button=document.getElementById('map-tiles');
  button.addEventListener('click',()=>{if(tiles){map.removeLayer(tiles);tiles=null;button.textContent='Afficher le fond de carte';}else{tiles=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OpenStreetMap contributors'}).addTo(map);button.textContent='Masquer le fond de carte';}});
  button.click();  // OpenStreetMap background shown by default; the button hides it
  const controls=document.getElementById('route-controls'), caption=document.getElementById('route-caption');
  const defaultCaption=caption.textContent;
  if(routes.length===1 && Array.isArray(routes[0].masked)){
    const masked=L.layerGroup(), speed=L.layerGroup(), points=routes[0].segments[0];
    routes[0].masked.forEach(s=>L.polyline(s,{color:'#80be06',weight:6}).addTo(masked));
    const speeds=points.map(p=>p[3]).filter(v=>v>0).sort((a,b)=>a-b);
    const median=speeds[Math.floor(speeds.length/2)];
    if(median){let segment=[],color=null;for(let i=1;i<points.length;i++){const value=points[i][3];const tone=value>median*1.1?'#ec9431':value>0&&value<median*.9?'#1688ff':'#80be06';if(tone!==color&&segment.length>1){L.polyline(segment,{color,weight:6}).addTo(speed);segment=[];}if(!segment.length)segment.push(points[i-1].slice(0,2));segment.push(points[i].slice(0,2));color=tone;}if(segment.length>1)L.polyline(segment,{color,weight:6}).addTo(speed);}
    const show=(mode)=>{[normalLayer,masked,speed].forEach(layer=>map.removeLayer(layer));(mode==='mask'?masked:mode==='speed'?speed:normalLayer).addTo(map);caption.textContent=mode==='mask'?(routes[0].masked.length?'Aperçu du tracé exporté : zones de 500 m autour des deux extrémités retirées.':'Aucun tracé ne resterait après masquage.'):mode==='speed'?'Allure par segment : bleu plus lent, vert proche de ta vitesse médiane, orange plus rapide.':defaultCaption;};
    const action=(label,mode)=>{const b=document.createElement('button');b.type='button';b.textContent=label;b.addEventListener('click',()=>show(mode));controls.append(b);};
    action('Parcours','normal');if(median)action('Allure','speed');action('Aperçu partage','mask');
  }
} else if(mapElement) {mapElement.textContent='Le module cartographique est indisponible.';}

const detail = json('detail-chart-data');
if(detail){const points=detail.points||[];lineChart('altitude-chart',points.map(p=>p[2]),'#1688ff',v=>`${Math.round(v)} m`);const metrics=detail.metrics||[];lineChart('hr-chart',metrics.map(p=>p[1]),'#eb5660',v=>`${Math.round(v)}`,[],{data:metrics.map(p=>p[2]>0?1000/p[2]:null),color:'#1688ff',format:paceLabel});}

const daily=json('daily-trends');
if(daily){const labels=daily.map(r=>r.date.slice(5,10).split('-').reverse().join('/'));lineChart('sleep-trend',daily.map(r=>r.sommeil_h??null),'#1688ff',v=>`${v.toFixed(1)} h`,labels);lineChart('heart-trend',daily.map(r=>r.repos_bpm??null),'#eb5660',v=>`${Math.round(v)}`,labels);}

const liveSection=['today','programme'].includes(document.body.dataset.section);
let feedbackDirty=false;
document.querySelector('#ressenti form')?.addEventListener('change',()=>{feedbackDirty=true;});
if(document.body.dataset.sync==='true'||liveSection){
  const initialStamp=document.body.dataset.syncStamp;
  const wasRunning=document.body.dataset.sync==='true';
  const poll=setInterval(async()=>{try{const result=await fetch('/etat',{credentials:'same-origin'});if(!result.ok)return;const data=await result.json();if(!feedbackDirty&&!data.active&&data.status.state!=='working'&&(wasRunning||(liveSection&&data.status.time&&data.status.time!==initialStamp))){clearInterval(poll);window.location.reload();}}catch{}},wasRunning?3000:30000);
}
