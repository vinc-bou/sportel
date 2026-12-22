"""Read-only Garmin connector; credentials are entered in the local console."""
import getpass
import json
import logging
import msvcrt
import os
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from garminconnect import Garmin

from core import empty_journal, number, pace, read_private, write_private

logging.disable(logging.CRITICAL)
os.environ.pop('GARMINTOKENS', None)


@contextmanager
def profile_lock(profile):
    profile.mkdir(parents=True, exist_ok=True)
    with (profile / 'sync.lock').open('a+b') as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def store_status(profile, message, state='ok', full_attempt=False):
    path = profile/'status.bin'
    status = read_private(path, {})
    stamp = datetime.now().isoformat(timespec='seconds')
    if full_attempt:
        status['last_full_attempt'] = stamp
    status.update(time=stamp, message=message, state=state)
    write_private(path, status)


def login(profile, interactive=False):
    token_file = profile / 'session.bin'
    token = read_private(token_file)
    if not interactive and not token:
        raise RuntimeError('Garmin non connecté')
    if interactive:
        garmin = Garmin(input('Adresse Garmin : ').strip(), getpass.getpass('Mot de passe Garmin : '),
                        prompt_mfa=lambda: input('Code Garmin : ').strip(), retry_attempts=1)
        garmin.login()
    else:
        garmin = Garmin(retry_attempts=1)
        garmin.login(token)
    journal = read_private(profile / 'journal.bin', empty_journal())
    if journal.get('profile') and journal['profile'] != garmin.profile_id:
        raise ValueError('Ce profil SPORTEL est lié à un autre compte Garmin.')
    journal['profile'] = garmin.profile_id
    write_private(profile / 'journal.bin', journal)
    write_private(token_file, garmin.client.dumps())
    return garmin, journal


def summarize(activity):
    minutes = number(activity.get('duration'), 60)
    km = number(activity.get('distance'), 1000)
    return {'date': activity['startTimeLocal'][:16], 'km': km, 'minutes': minutes,
            'allure': pace(minutes, km) + '/km' if minutes and km else None,
            'bpm': number(activity.get('averageHR')), 'pic': number(activity.get('maxHR')),
            'pas_min': number(activity.get('averageRunningCadenceInStepsPerMinute')),
            'Dplus_m': number(activity.get('elevationGain')), 'effet_aerobie': number(activity.get('aerobicTrainingEffect'))}


def daily(garmin, day, failures):
    def fetch(fn):
        try:
            return fn(day) or {}
        except Exception as exc:
            if any(word in type(exc).__name__ for word in ('TooMany', 'Authentication')):
                raise
            failures.add(fn.__name__)
            return {}
    stats = fetch(garmin.get_stats)
    sleep_data = fetch(garmin.get_sleep_data)
    sleep = sleep_data.get('dailySleepDTO') or {}
    scores = sleep.get('sleepScores') or sleep_data.get('sleepScores') or {}
    overall = scores.get('overall') or {} if isinstance(scores, dict) else {}
    hrv = fetch(garmin.get_hrv_data).get('hrvSummary') or {}
    return {'date': day, 'detail_version': 2, 'repos_bpm': number(stats.get('restingHeartRate')) or None,
            'FC_min': number(stats.get('minHeartRate')) or None, 'FC_max': number(stats.get('maxHeartRate')) or None,
            'sommeil_h': number(sleep.get('sleepTimeSeconds'), 3600) or None, 'VFC_ms': number(hrv.get('lastNightAvg')) or None,
            'sommeil_score': number(overall.get('value')) if isinstance(overall, dict) else number(overall), 'profond_min': number(sleep.get('deepSleepSeconds'), 60),
            'leger_min': number(sleep.get('lightSleepSeconds'), 60), 'paradoxal_min': number(sleep.get('remSleepSeconds'), 60),
            'eveil_min': number(sleep.get('awakeSleepSeconds'), 60),
            'pas': number(stats.get('totalSteps')), 'stress': number(stats.get('averageStressLevel')),
            'BodyBattery_max': number(stats.get('bodyBatteryHighestValue')), 'BodyBattery_min': number(stats.get('bodyBatteryLowestValue'))}


def route_path(profile, activity_id):
    if not str(activity_id).isascii() or not str(activity_id).isdigit():
        raise ValueError('Identifiant de course invalide.')
    return profile / 'routes' / (str(activity_id) + '.bin')


def get_route(profile, activity_id, garmin):
    path = route_path(profile, activity_id)
    cached = read_private(path)
    if cached and cached.get('points'):
        return cached
    details = garmin.get_activity_details(str(activity_id), maxchart=1000, maxpoly=2500)
    polyline = (details.get('geoPolylineDTO') or {}).get('polyline') or []
    points = []
    for point in polyline:
        lat, lon = point.get('lat'), point.get('lon')
        if not isinstance(lat, (int,float)) or not isinstance(lon, (int,float)) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            continue
        points.append([lat, lon, number(point.get('altitude')), number(point.get('speed')),
                       number(point.get('distanceInMeters')), number(point.get('time'))])
    descriptors = {d.get('key'): d.get('metricsIndex') for d in details.get('metricDescriptors', [])}
    metric_points = []
    for item in details.get('activityDetailMetrics', []):
        values = item.get('metrics', [])
        def metric(name):
            idx = descriptors.get(name)
            return number(values[idx]) if isinstance(idx, int) and idx < len(values) else None
        metric_points.append([metric('sumDistance'), metric('directHeartRate'), metric('directSpeed'), metric('directElevation')])
    result = {'points': points, 'metrics': metric_points}
    if points:
        write_private(path, result)
    return result


def synchronize(profile, interactive=False, activity_id=None):
    with profile_lock(profile):
        try:
            store_status(profile, 'Connexion Garmin en cours…', 'working', full_attempt=activity_id is None)
            garmin, journal = login(profile, interactive)
            if activity_id is not None:
                if activity_id not in journal['runs']:
                    raise ValueError('Course introuvable.')
                route = get_route(profile, activity_id, garmin)
                write_private(profile/'session.bin', garmin.client.dumps())
                store_status(profile, 'Tracé GPS actualisé' if route['points'] else 'Aucun tracé GPS disponible')
                return
            failures = set()
            rows = garmin.get_activities(0, 100, activitytype='running')
            if not isinstance(rows, list):
                raise ValueError('Liste Garmin invalide.')
            for activity in rows:
                identifier = str(activity['activityId'])
                old = journal['runs'].get(identifier, {})
                journal['runs'][identifier] = {**old, **{k:v for k,v in summarize(activity).items() if v is not None}}
            write_private(profile/'journal.bin', journal)
            for offset in range(28):
                day = (date.today()-timedelta(days=offset)).isoformat()
                old = journal['days'].get(day, {})
                if offset > 1 and old.get('repos_bpm') and (offset > 6 or old.get('detail_version', 0) >= 2):
                    continue
                row = daily(garmin, day, failures)
                journal['days'][day] = {**old, **{k:v for k,v in row.items() if v is not None}}
                write_private(profile/'journal.bin', journal)
                time.sleep(1)
            if rows:
                try:
                    get_route(profile, str(rows[0]['activityId']), garmin)
                except Exception:
                    failures.add('tracé GPS')
            write_private(profile/'session.bin', garmin.client.dumps())
            store_status(profile, 'Garmin synchronisé' if not failures else 'Synchronisation partielle : ' + ', '.join(sorted(failures)), 'ok' if not failures else 'partial')
        except Exception as exc:
            if isinstance(exc, ValueError) and str(exc).startswith('Ce profil SPORTEL'):
                message = str(exc)
            elif 'Authentication' in type(exc).__name__ or not (profile/'session.bin').exists():
                message = 'Connexion Garmin nécessaire. Utilise « Connecter Garmin ».'
            elif 'TooMany' in type(exc).__name__:
                message = 'Garmin limite les requêtes. Réessaie plus tard.'
            else:
                message = 'Synchronisation indisponible (' + type(exc).__name__ + '). Les données locales sont conservées.'
            store_status(profile, message, 'error')
            if interactive:
                print(message)
            raise


if __name__ == '__main__':
    profile = Path(sys.argv[1])
    print('SPORTEL — connexion Garmin locale. Saisis le même compte pour conserver ton historique.')
    try:
        synchronize(profile, interactive=True)
        print('Garmin connecté. Tu peux revenir dans SPORTEL.')
    except Exception:
        print('Connexion non terminée. Tu peux réessayer depuis SPORTEL.')
    input('Appuie sur Entrée pour fermer cette fenêtre.')
