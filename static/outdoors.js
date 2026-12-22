'use strict';
const outside = document.querySelector('.outside');
if (outside) {
  const el = id => document.getElementById(id);
  const cityForm = el('search-city');
  const choices = el('choices');
  el('edit-city').onclick = () => el('city-dialog').showModal();
  async function searchPlace(values) {
    choices.textContent = 'Recherche…';
    try {
      const body = new URLSearchParams({csrf:cityForm.elements.csrf.value,...values});
      const result = await (await fetch('/lieu',{method:'POST',body})).json();
      if(result.saved) return location.reload();
      choices.textContent = result.error || (result.cities.length ? 'Confirmer la commune' : 'Aucune commune trouvée.');
      result.cities?.forEach((name,choice) => {
        const button = document.createElement('button');
        button.textContent = name;
        button.className = 'button';
        button.onclick = () => searchPlace({choice});
        choices.append(button);
      });
    } catch { choices.textContent = 'Recherche indisponible. Réessaie dans un instant.'; }
  }
  cityForm.onsubmit = event => {
    event.preventDefault();
    searchPlace({city:cityForm.elements.city.value});
  };
  el('locate').onclick = () => {
    choices.textContent = 'Localisation…';
    navigator.geolocation.getCurrentPosition(
      ({coords})=>searchPlace({lat:coords.latitude.toFixed(2),lon:coords.longitude.toFixed(2)}),
      ()=>choices.textContent='Position indisponible. Saisis ta commune.',{timeout:10000});
  };
  async function refreshWeather() {
    const show = ok => ['wx-icon','temp','wind-box','rain-box'].forEach(id => el(id).toggleAttribute('hidden', !ok));
    try {
      const data = await (await fetch('/local/meteo')).json();
      if(!data.time) throw Error();
      el('wx-icon').firstElementChild.setAttribute('href','#w-'+data.icon);
      el('temp').textContent = data.temp+'°';
      el('conditions').textContent = data.label;
      el('wx-now').title = 'Mesure de '+data.time.slice(11,16)+' · Open-Meteo';
      el('wind').textContent = data.wind+' km/h';
      el('rain').textContent = data.rain.toLocaleString('fr')+' mm';
      show(true);
    } catch {
      el('conditions').textContent='Météo indisponible';
      show(false);
    }
  }
  const tones = {'À envisager':'lime','À évaluer':'blue','Trop tôt':'amber','Attendre':'amber'};
  async function refreshRaces() {
    const list=el('race-list');
    try {
      const data=await (await fetch('/local/courses')).json();
      if(!data.ok) throw Error();
      el('calendar').href=data.calendar;
      list.textContent=data.rows.length?'':'Aucune épreuve confirmée dans la sélection disponible.';
      for(const row of data.rows) {
        const day=new Date(row.day+'T12:00');
        const event=document.createElement('article');
        const stamp=document.createElement('time');
        stamp.dateTime=row.day;
        for(const [cls,text] of [['wd',day.toLocaleDateString('fr',{weekday:'short'}).replace('.','')],['dn',day.getDate()],['mo',day.toLocaleDateString('fr',{month:'short'})]]) {
          const part=document.createElement('span'); part.className=cls; part.textContent=text; stamp.append(part);
        }
        const body=document.createElement('div');
        const link=document.createElement('a');
        link.href=row.url; link.target='_blank'; link.rel='noreferrer';
        link.textContent=row.name+' · '+row.km.toLocaleString('fr')+' km';
        const details=document.createElement('p');
        details.textContent=row.city+' · à '+row.away+' km';
        body.append(link,details);
        const verdict=document.createElement('span');
        verdict.className='verdict-chip '+(tones[row.verdict]||'blue');
        verdict.textContent=row.verdict;
        verdict.title=row.reason;
        event.append(stamp,body,verdict);
        list.append(event);
      }
      if(data.rows.length) {
        el('race-advice-text').textContent=data.rows[0].name+' : '+data.rows[0].reason;
        el('race-advice').hidden=false;
      }
    } catch { list.textContent='Sélection indisponible. Consulte le calendrier ci-dessous.'; }
  }
  if(outside.dataset.place) {
    refreshWeather();
    refreshRaces();
    setInterval(refreshWeather,900000);
    setInterval(refreshRaces,21600000);
  }
  const opened = new Date().toDateString();
  setInterval(()=>{if(new Date().toDateString()!==opened && !el('city-dialog').open) location.reload();},60000);
}
