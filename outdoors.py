import json
import re
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import requests
from core import haversine, run_date, recent_runs


def forecast_weeks(plan, settings):
    monday = date.fromisoformat(plan['days'][0]['date'])
    target = date.fromisoformat(settings['target'])
    easy = plan['phase'] == 'Reprise'
    duration = max(10, min(25 if easy else 60, plan['week_budget'] // len(settings['days']) // 5 * 5))
    weeks = []
    for i in range(1, 4):
        start = monday + timedelta(weeks=i)
        slots = []
        for n in sorted(settings['days']):
            day = start + timedelta(days=n)
            if day > target or settings.get('pain'):
                continue
            if (n-1)%7 in settings['days'] and (not slots or slots[-1][0] == n-1):
                if n != 0 or 6 in settings['days']:
                    continue
            slots.append((n, day.strftime('%d/%m'), 'Course-marche' if easy else 'Endurance facile', duration))
        message = 'Course suspendue' if settings.get('pain') else 'Objectif passé' if start > target else 'Selon récupération'
        weeks.append(dict(start=start, end=start+timedelta(days=6), slots=slots, message=message))
    return weeks


def cities(query):
    if 'lat' in query:
        lat, lon = round(float(query['lat']), 2), round(float(query['lon']), 2)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError()
        params = dict(lat=lat, lon=lon)
    else:
        name = query.get('city','').strip()
        if not 2 <= len(name) <= 80:
            raise ValueError()
        params = {'codePostal' if name.isdigit() else 'nom': name}
    response = requests.get('https://geo.api.gouv.fr/communes', params=dict(**params,fields='centre,departement,region',limit=10,boost='population'),timeout=6)
    response.raise_for_status()
    return [dict(name=c['nom'], region=c['region']['nom'], department=c['departement']['nom'],
                 code=c['departement']['code'], coords=c['centre']['coordinates'][::-1])
            for c in response.json() if all(c.get(k) for k in ('centre','departement','region'))][:10]


@lru_cache(maxsize=64)
def weather(lat, lon, interval):
    response = requests.get('https://api.open-meteo.com/v1/forecast',params=dict(latitude=round(lat,2),longitude=round(lon,2),
        current='temperature_2m,precipitation,weather_code,wind_speed_10m',timezone='auto'),timeout=7)
    response.raise_for_status()
    c = response.json()['current']
    code = c['weather_code']
    label, icon = next((name, icon) for upper,name,icon in [(0,'Ciel clair','sun'),(2,'Éclaircies','partly'),(3,'Nuageux','cloud'),
        (48,'Brouillard','fog'),(57,'Bruine','rain'),(67,'Pluie','rain'),(77,'Neige','snow'),(82,'Averses','rain'),(86,'Neige','snow'),
        (100,'Orage','storm')] if code <= upper)
    return dict(label=label,icon=icon,temp=round(c['temperature_2m']),rain=c['precipitation'],wind=round(c['wind_speed_10m']),time=c['time'])


def slug(name):
    latin = unicodedata.normalize('NFD', name.lower()).encode('ascii','ignore').decode()
    return re.sub('[^a-z0-9]+','-',latin.strip()).strip('-')


@lru_cache(maxsize=100)
def events(url, interval):
    response = requests.get(url,timeout=7)
    response.raise_for_status()
    match = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>',response.text,re.S)
    if not match:
        raise ValueError()
    return json.loads(match[1])['props']['pageProps']['nextEvents']


def races(place, journal, plan, settings):
    region = 'https://www.finishers.com/ou-courir/europe/france/'+slug(place['region'])
    department = region+'/'+slug(place['department'])
    result = {}
    ok = False
    today = date.today()
    longest = max((r.get('km') or 0 for _,r in recent_runs(journal) if 0 <= (today-run_date(r)).days <= 42),default=0)
    for url in (department, region):
        try:
            rows = events(url,int(time.time()/21600))
            ok = True
        except (requests.RequestException,ValueError,KeyError,TypeError):
            continue
        for row in rows:
            try:
                if row.get('raceStatus') != 'confirmed' or row.get('raceDiscipline') not in ('road','trail','running','nature','cross'):
                    continue
                day = datetime.fromtimestamp(row['raceDate'],timezone.utc).date()
                geo = row['_geoloc']
                distance = haversine(place['coords'], [geo['lat'],geo['lng']])/1000
                if day < today or distance > 50 or row['raceDistanceUnit'] != 'meters':
                    continue
                km = row['raceDistance']/1000
                if not km or not re.fullmatch('[a-z0-9-]+', row['eventSlug']):
                    continue
                if settings['pain'] or plan['alerts'] or plan['session_reasons']:
                    verdict, reason = 'Attendre', 'Réévalue ta récupération avant de t’inscrire.'
                elif not longest or plan['recovery']=='Données partielles':
                    verdict, reason = 'À évaluer', 'Il manque des repères récents pour te conseiller.'
                elif km > longest*1.15:
                    verdict, reason = 'Trop tôt', 'Distance supérieure à tes sorties des six dernières semaines.'
                elif km > longest or row['raceDiscipline'] == 'trail' or (day-today).days < 7:
                    verdict, reason = 'À évaluer', 'Vérifie le relief et le délai de récupération.'
                else:
                    verdict, reason = 'À envisager', 'Distance déjà couverte récemment. Confirme selon ta forme et le relief.'
                result[row['eventSlug']] = dict(name=row['eventName'],city=row['city'],away=round(distance),
                    km=round(km,2),day=day.isoformat(),verdict=verdict,reason=reason,url='https://www.finishers.com/course/'+row['eventSlug'])
            except (KeyError,TypeError,ValueError,OverflowError):
                continue
    return dict(rows=sorted(result.values(),key=lambda r:r['day']),ok=ok,calendar=department)
