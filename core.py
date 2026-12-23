"""Local, account-scoped training data and share format."""
import json
import math
import os
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from statistics import median

import win32crypt


def write_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
    encrypted = win32crypt.CryptProtectData(raw, None, None, None, None, 1)
    fd, temporary = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(encrypted)
        for attempt in range(4):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(.05)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_private(path, default=None):
    if not path.exists():
        return default
    raw = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1]
    return json.loads(raw)


def number(value, divisor=1):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
        return round(value / divisor, 2)


def pace(minutes, km):
    if not minutes or not km:
        return '—'
    seconds = round(minutes * 60 / km)
    return f'{seconds // 60}:{seconds % 60:02}'


def empty_journal():
    return {'days': {}, 'runs': {}}


def default_settings(legacy=False):
    return {'goal': 'Marathon', 'target': '2027-12-19' if legacy else (date.today() + timedelta(weeks=26)).isoformat(),
            'started': date.today().isoformat(), 'days': [1, 3] if legacy else [0, 2, 5], 'recovery': legacy, 'pain': False, 'challenge': 100}


def recent_runs(journal):
    return sorted(journal.get('runs', {}).items(), key=lambda item: item[1].get('date', ''), reverse=True)


def run_date(run):
    return date.fromisoformat(run['date'][:10])


def readiness(journal, now):
    days = journal.get('days', {})
    today = days.get(now.isoformat(), {})
    past = [v for k, v in days.items() if 0 < (now - date.fromisoformat(k)).days <= 14]
    resting = [v['repos_bpm'] for v in past if v.get('repos_bpm')]
    hrv = [v['VFC_ms'] for v in past if v.get('VFC_ms')]
    stress = [v['stress'] for v in past if v.get('stress') is not None]
    alerts = []
    if today.get('sommeil_h') is not None and today['sommeil_h'] < 6:
        alerts.append('Sommeil court')
    if len(resting) >= 4 and today.get('repos_bpm') and today['repos_bpm'] >= median(resting) + 7:
        alerts.append('FC au repos élevée par rapport à ton historique')
    if len(hrv) >= 4 and today.get('VFC_ms') and today['VFC_ms'] < median(hrv) * .75:
        alerts.append('VFC plus basse que d’habitude')
    if len(stress) >= 4 and today.get('stress') is not None and today['stress'] >= median(stress) + 15:
        alerts.append('Stress plus élevé que d’habitude')
    if not today.get('repos_bpm') or today.get('sommeil_h') is None:
        return 'Données partielles', alerts, today
    return ('À surveiller' if alerts else 'Correcte'), alerts, today


def daily_summary(journal, now=None):
    now = now or date.today()
    recovery, alerts, current = readiness(journal, now)
    past = [v for k, v in journal.get('days', {}).items() if 0 < (now-date.fromisoformat(k)).days <= 14]
    reference = {}
    for key in ('repos_bpm', 'sommeil_h', 'VFC_ms', 'stress', 'BodyBattery_max'):
        values = [row[key] for row in past if row.get(key) is not None]
        reference[key] = round(median(values), 1) if len(values) >= 4 else None
    recent = [journal.get('days', {}).get((now-timedelta(days=i)).isoformat(), {'date':(now-timedelta(days=i)).isoformat()}) for i in range(6,-1,-1)]
    return {'current':current, 'reference':reference, 'recovery':recovery, 'alerts':alerts, 'recent':recent}


def training(journal, settings, now=None, feedback=None):
    """Recalculate only the current week from completed sessions, recovery and feedback."""
    now = now or date.today()
    feedback = feedback or {}
    monday = now - timedelta(days=now.weekday())
    target = date.fromisoformat(settings['target'])
    scheduled = sorted(set(settings['days']))
    completed = [(identifier,r) for identifier,r in recent_runs(journal) if r.get('minutes') and run_date(r) <= now]
    runs = [r for _,r in completed]
    previous_weeks = [sum(r['minutes'] for r in runs if monday - timedelta(weeks=i) <= run_date(r) < monday - timedelta(weeks=i-1)) for i in range(1, 5)]
    active = [x for x in previous_weeks if x > 0]
    last_week = previous_weeks[0]
    baseline = min(last_week, median(active)) if last_week and active else 0
    longest = max((r['minutes'] for r in runs if (now-run_date(r)).days <= 28), default=0)
    recovery, alerts, today = readiness(journal, now)
    session_reasons = []
    block_through = now-timedelta(days=1)
    newest = completed[0] if completed else None
    recent_feedback = feedback.get(newest[0], {}) if newest else {}
    if newest and 0 <= (now-run_date(newest[1])).days <= 2:
        last_day = run_date(newest[1])
        previous = [r['minutes'] for _,r in completed[1:] if 0 <= (last_day-run_date(r)).days <= 45][:6]
        if newest[1].get('effet_aerobie', 0) and newest[1]['effet_aerobie'] >= 4:
            session_reasons.append('Dernière sortie exigeante selon Garmin')
        if len(previous) >= 3 and newest[1]['minutes'] > median(previous)*1.3:
            session_reasons.append('Dernière sortie plus longue que d’habitude')
        if recent_feedback.get('effort', 0) >= 7:
            session_reasons.append('Effort ressenti élevé')
        if recent_feedback.get('fatigue') == 'tired':
            session_reasons.append('Fatigue ressentie après la sortie')
        if recent_feedback.get('sleep') == 'poor':
            session_reasons.append('Sommeil ressenti perturbé')
        if recent_feedback.get('pain') in ('discomfort','pain'):
            session_reasons.append('Gêne ou douleur signalée après la sortie')
        if session_reasons:
            block_through = last_day+timedelta(days=2)
    weeks_remaining = max(0, math.ceil((target - monday).days / 7))
    phase = 'Reprise' if settings['recovery'] or baseline < 60 else 'Fondation'
    if phase != 'Reprise' and weeks_remaining <= 3:
        phase = 'Affûtage'
    elif phase != 'Reprise' and weeks_remaining <= 12:
        phase = 'Préparation spécifique'
    budget = (baseline or len(scheduled)*25) * 1.05
    if alerts or session_reasons:
        budget *= .8
    current_week = sum(r['minutes'] for r in runs if monday <= run_date(r) <= now)
    remaining = max(0, budget-current_week)
    quality_allowed = phase == 'Préparation spécifique' and baseline >= 140 and longest >= 45 and len(scheduled) >= 3 and not alerts and not session_reasons and recovery == 'Correcte' and recent_feedback.get('effort', 10) <= 5 and recent_feedback.get('pain') == 'none' and recent_feedback.get('fatigue') in ('good','normal')
    long = min(150, max(15, round(min(budget*.44, longest*1.05 if longest else 20)/5)*5)) if len(scheduled) >= 3 else 0
    standard = max(10, min(75, math.floor((budget-long)/(len(scheduled)-1 if long else len(scheduled))/5)*5))
    if settings['recovery'] or not baseline:
        standard = min(standard, 25)
    if longest:
        standard = min(standard, max(10, math.floor(longest)))
    if alerts or session_reasons or recovery == 'Données partielles':
        standard = max(10, round(standard * .75 / 5) * 5)
    long = max(standard, long)
    if phase == 'Affûtage':
        standard = max(10, round(standard * .7 / 5) * 5)
        long = standard
    if settings['recovery'] or alerts or session_reasons or recovery == 'Données partielles':
        long = standard
    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        actual = [r for r in runs if run_date(r) == day]
        is_current = day == now
        minutes = 0
        kind = 'Repos'
        details = 'Marche douce ou repos selon tes sensations.'
        if actual:
            kind = 'Course réalisée'
            minutes = round(sum(r['minutes'] for r in actual))
            details = f'{len(actual)} sortie(s) enregistrée(s) sur Garmin.'
        elif settings.get('pain'):
            details = 'Douleur signalée : suspendre la course et demander un avis professionnel avant reprise.'
        elif day.weekday() in scheduled and day >= now and day <= target:
            ran_yesterday = any(run_date(r) == day - timedelta(days=1) for r in runs)
            if ran_yesterday or day <= block_through or (is_current and alerts):
                kind = 'Récupération'
                details = 'Marche ou repos. La séance sera réévaluée selon ta récupération et ton prochain bilan.'
            elif remaining < 10:
                kind = 'Récupération'
                details = 'Le volume de course prévu cette semaine est déjà presque atteint. Marche ou repos.'
            else:
                is_long = day.weekday() == scheduled[-1] and len(scheduled) >= 3
                minutes = min(long if is_long else standard, math.floor(remaining/5)*5)
                is_quality = quality_allowed and minutes >= 35 and day.weekday() == scheduled[0]
                remaining -= minutes
                kind = 'Course-marche' if phase == 'Reprise' else ('Endurance soutenue' if is_quality else 'Sortie longue' if is_long and minutes > standard else 'Endurance facile')
                if kind == 'Course-marche':
                    details = f'5 min de marche, {max(1, minutes-10)} min de course-marche facile, puis 5 min de marche. Arrête si la douleur revient.' if minutes >= 15 else 'Marche douce et courtes alternances à allure confortable. Arrête si la douleur revient.'
                elif is_quality and minutes >= 35:
                    details = '10 min faciles, 3 × 5 min à effort soutenu mais contrôlé avec 2 min faciles entre blocs, puis retour au calme.'
                else:
                    details = f'5 min d’échauffement, {max(1, minutes-10)} min à allure de conversation, puis 5 min de retour au calme.'
        days.append({'date': day.isoformat(), 'kind': kind, 'minutes': minutes, 'detail': details, 'actual': bool(actual), 'today': is_current})
    current = days[now.weekday()]
    recommendation = current['detail']
    if current['actual']:
        recommendation = 'Sortie enregistrée. Le programme est recalculé à partir de cette séance et du bilan de récupération.'
    if settings.get('pain'):
        recommendation = 'Une douleur est signalée. Suspendre la course et demander un avis professionnel avant reprise.'
    elif alerts or session_reasons:
        recommendation = ' · '.join(alerts+session_reasons) + '. ' + recommendation
    total = sum(r['minutes'] for r in runs if 0 <= (now - run_date(r)).days < 7)
    week_km = sum(r.get('km') or 0 for r in runs if 0 <= (now - run_date(r)).days < 7)
    start = date.fromisoformat(settings.get('started', now.isoformat()))
    progress = max(0, min(100, round((now-start).days*100/max(1,(target-start).days))))
    return {'days': days, 'current': current, 'phase': phase, 'weeks_remaining': weeks_remaining, 'progress': progress, 'recovery': recovery,
            'alerts': alerts, 'session_reasons':session_reasons, 'today': today, 'advice': recommendation, 'week_minutes': round(total), 'week_km': round(week_km, 1),
            'baseline': round(baseline), 'planned': sum(d['minutes'] for d in days), 'week_budget':round(budget), 'week_completed':round(current_week)}


def haversine(a, b):
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    delta = math.radians(b[0]-a[0])
    lon = math.radians(b[1]-a[1])
    return 6371000 * 2 * math.asin(min(1, math.sqrt(math.sin(delta/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(lon/2)**2)))


def trim_route(points, radius=500):
    """Remove all points within the endpoint radius; split rather than bridge gaps."""
    if len(points) < 2:
        return []
    first, last = points[0], points[-1]
    segments, current = [], []
    for point in points:
        if haversine(first, point) >= radius and haversine(last, point) >= radius:
            current.append(point[:2])
        elif current:
            if len(current) > 1:
                segments.append(current)
            current = []
    if len(current) > 1:
        segments.append(current)
    return segments


def export_activity(author, activity, points, include_map=False):
    return {'format': 'sportel-activity-1', 'author': author, 'date': activity['date'][:10],
            'km': activity.get('km'), 'minutes': activity.get('minutes'), 'elevation': activity.get('Dplus_m'),
            'segments': trim_route(points) if include_map else []}


def validate_transfer(data):
    if not isinstance(data, dict) or data.get('format') != 'sportel-activity-1':
        raise ValueError('Format SPORTEL non reconnu.')
    author = data.get('author')
    if not isinstance(author, str) or not 1 <= len(author) <= 64 or any(ord(c)<32 for c in author):
        raise ValueError('Auteur invalide.')
    day = data.get('date')
    if not isinstance(day, str) or len(day) != 10:
        raise ValueError('Date invalide.')
    date.fromisoformat(day)
    for key, maximum in [('km', 1000), ('minutes', 10080), ('elevation', 50000)]:
        value = data.get(key)
        if value is not None and (number(value) is None or value > maximum):
            raise ValueError('Statistique invalide.')
    segments = data.get('segments', [])
    if not isinstance(segments, list) or len(segments) > 500:
        raise ValueError('Tracé invalide.')
    count = 0
    for segment in segments:
        if not isinstance(segment, list) or len(segment) < 2:
            raise ValueError('Tracé invalide.')
        count += len(segment)
        for point in segment:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) for v in point) or abs(point[0]) > 90 or abs(point[1]) > 180:
                raise ValueError('Coordonnées invalides.')
    if count > 10000:
        raise ValueError('Tracé trop volumineux.')
    identifier = data.get('id')
    if identifier is not None and (not isinstance(identifier,str) or len(identifier)!=32 or any(ch not in '0123456789abcdef' for ch in identifier)):
        raise ValueError('Identifiant de partage invalide.')
    return {key: data.get(key) for key in ('format','author','date','km','minutes','elevation','id')} | {'segments': segments}


FEELINGS = {'fatigue': {'good': 'en forme', 'normal': 'normale', 'tired': 'fatigue inhabituelle'},
            'sleep': {'good': 'bon', 'normal': 'moyen', 'poor': 'mauvais'},
            'pain': {'none': 'aucune', 'discomfort': 'gêne légère', 'pain': 'douleur qui gêne la course'}}


def coach_facts(journal, settings, plan, feedback, now=None):
    """Plain French facts for the AI coach: interpreted signals, never raw numbers alone."""
    now = now or date.today()
    names = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']
    bilan = daily_summary(journal, now)
    lines = [f"Aujourd’hui : {names[now.weekday()]} {now.strftime('%d/%m/%Y')}.",
             f"Objectif : {settings['goal']} le {date.fromisoformat(settings['target']).strftime('%d/%m/%Y')}, "
             f"phase {plan['phase']}, {plan['weeks_remaining']} semaines restantes.",
             f"Récupération du jour : {plan['recovery']}.",
             'Signaux : ' + ('; '.join(plan['alerts'] + plan['session_reasons']) or 'aucun signal d’alerte') + '.',
             'Douleur déclarée dans le profil : ' + ('oui, course suspendue' if settings.get('pain') else 'non') + '.']
    labels = {'sommeil_h': ('Sommeil', 'h'), 'repos_bpm': ('FC au repos', 'bpm'), 'VFC_ms': ('VFC', 'ms'), 'stress': ('Stress', '/100')}
    measures = []
    for key, (label, unit) in labels.items():
        value, usual = bilan['current'].get(key), bilan['reference'].get(key)
        if value is not None:
            measures.append(f'{label} {value:g} {unit}' + (f' (habituellement {usual:g})' if usual is not None else ''))
    lines.append('Mesures du jour : ' + ('; '.join(measures) or 'pas encore synchronisées') + '.')
    lines.append('Programme de la semaine (calculé par SPORTEL, limites de sécurité) :')
    for index, day in enumerate(plan['days']):
        when = names[index] + ' ' + day['date'][8:10] + '/' + day['date'][5:7]
        lines.append(f"- {when}{' (aujourd’hui)' if day['today'] else ''} : {day['kind']}"
                     + (f", {day['minutes']} min" if day['minutes'] else '') + f". {day['detail']}")
    lines.append(f"Volume de la semaine : {plan['week_completed']} min courues sur {plan['week_budget']} min prévues au maximum.")
    runs = recent_runs(journal)
    if runs:
        identifier, run = runs[0]
        detail = [f"{run['date'][:10]}", f"{run.get('km') or 0:g} km", f"{round(run.get('minutes') or 0)} min"]
        if run.get('allure'):
            detail.append('allure ' + run['allure'])
        if run.get('bpm'):
            detail.append(f"FC moyenne {run['bpm']:g}")
        lines.append('Dernière sortie : ' + ', '.join(detail) + '.')
        felt = feedback.get(identifier)
        if felt:
            parts = [f"effort {felt['effort']}/10" if felt.get('effort') else None] + [
                f'{label} : {FEELINGS[key][felt[key]]}' for key, label in (('fatigue', 'fatigue'), ('sleep', 'sommeil'), ('pain', 'douleur'))
                if felt.get(key) in FEELINGS[key]]
            lines.append('Ressenti après cette sortie : ' + ', '.join(p for p in parts if p) + '.')
        else:
            lines.append('Ressenti après cette sortie : pas encore renseigné.')
    else:
        lines.append('Aucune sortie importée pour l’instant.')
    return '\n'.join(lines)
