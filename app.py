"""SPORTEL: private, local Windows running coach."""
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for, Response
from werkzeug.security import check_password_hash, generate_password_hash

from core import (coach_facts, daily_summary, default_settings, empty_journal, export_activity, pace, read_private,
                  recent_runs, run_date, training, trim_route, validate_transfer, write_private)
from garmin_service import route_path, synchronize
from outdoors import cities, forecast_weeks, weather, races
from requests import RequestException

ROOT = Path(os.environ.get('SPORTEL_DATA', Path(os.environ['LOCALAPPDATA'])/'SPORTEL'/'data'))
PROFILES = ROOT/'profiles'
PROFILES.mkdir(parents=True, exist_ok=True)
DB = ROOT/'accounts.sqlite3'
APP_PATH = Path(__file__).resolve().parent
app = Flask(__name__)
secret = read_private(ROOT/'secret.bin')
if not secret:
    secret = secrets.token_hex(32)
    write_private(ROOT/'secret.bin', secret)
app.config.update(SECRET_KEY=secret, MAX_CONTENT_LENGTH=2_000_000, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE='Strict', TRUSTED_HOSTS=['127.0.0.1','localhost'],
                  PERMANENT_SESSION_LIFETIME=timedelta(days=14))


@contextmanager
def db():
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


with db() as conn:
    conn.execute('CREATE TABLE IF NOT EXISTS accounts (identifier TEXT PRIMARY KEY, label TEXT NOT NULL, password TEXT NOT NULL, profile TEXT UNIQUE NOT NULL)')


def account():
    identifier = session.get('user')
    if identifier:
        with db() as conn:
            return conn.execute('SELECT * FROM accounts WHERE identifier=?', (identifier,)).fetchone()


def current_profile():
    row = account()
    if not row:
        abort(401)
    return PROFILES/row['profile']


def csrf():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


@app.before_request
def protect():
    if request.method == 'POST':
        if not hmac.compare_digest(str(session.get('csrf', '')), str(request.form.get('csrf', ''))) or not session.get('csrf'):
            abort(400, 'Requête expirée, recharge la page.')
    if request.endpoint not in {'login', 'register', 'static', 'health'} and not account():
        return redirect(url_for('login'))


@app.after_request
def headers(response):
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://tile.openstreetmap.org; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Cache-Control'] = 'no-store'
    return response


app.jinja_env.globals.update(csrf=csrf, pace=pace)
app.jinja_env.filters['decimal'] = lambda value: ('—' if value is None else f'{value:g}'.replace('.', ','))
app.jinja_env.filters['day'] = lambda value: datetime.fromisoformat(value[:10]).strftime('%d/%m/%Y') if value else '—'
app.jinja_env.filters['duration'] = lambda value: '—' if value is None else (f'{round(value)//60} h {round(value)%60:02}' if value >= 60 else f'{round(value)} min')
app.jinja_env.globals['weekdays'] = ['Lun','Mar','Mer','Jeu','Ven','Sam','Dim']
MONTHS = ['Janvier','Février','Mars','Avril','Mai','Juin','Juillet','Août','Septembre','Octobre','Novembre','Décembre']
app.jinja_env.filters['month'] = lambda value: f'{MONTHS[int(value[5:7])-1]} {value[:4]}' if value else '—'
app.jinja_env.globals['invite_url'] = 'https://github.com/vinc-bou/sportel/releases/download/v2.4.1/SPORTEL-Installer.exe'
app.jinja_env.globals['goal_km'] = {'Marathon':'42,195','Semi-marathon':'21,1'}


@app.get('/health')
def health():
    return {'status': 'ok', 'name': 'SPORTEL', 'version': '2.0'}


def set_login(row):
    session.clear()
    session['user'] = row['identifier']
    session.permanent = True


attempts = {}
attempts_lock = threading.Lock()
dummy_hash = generate_password_hash(secrets.token_hex(16))


@app.route('/connexion', methods=['GET','POST'])
def login():
    if account():
        return redirect(url_for('home'))
    with db() as conn:
        first = conn.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 0
    if first:
        return redirect(url_for('register'))
    if request.method == 'POST':
        identifier = request.form.get('identifier','').strip().lower()
        if len(identifier) > 254:
            flash('Identifiant trop long.')
            return render_template('auth.html', mode='login'), 400
        password = request.form.get('password','')[:1024]
        now = time.monotonic()
        with attempts_lock:
            recent = [t for t in attempts.get(identifier, []) if now-t < 300]
            attempts[identifier] = recent
            blocked = len(recent) >= 5
            if not blocked:
                recent.append(now)
        if blocked:
            flash('Trop de tentatives. Attends cinq minutes.')
            return render_template('auth.html', mode='login'), 429
        with db() as conn:
            row = conn.execute('SELECT * FROM accounts WHERE identifier=?', (identifier,)).fetchone()
        correct = check_password_hash(row['password'] if row else dummy_hash, password)
        if row and correct:
            with attempts_lock:
                attempts.pop(identifier, None)
            set_login(row)
            return redirect(url_for('home'))
        flash('Identifiant ou mot de passe incorrect.')
    return render_template('auth.html', mode='login')


@app.route('/inscription', methods=['GET','POST'])
def register():
    if account():
        return redirect(url_for('home'))
    with db() as conn:
        first = conn.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 0
    if request.method == 'POST':
        identifier = request.form.get('identifier','').strip()
        nickname = request.form.get('nickname','').strip()
        email = len(identifier) <= 254 and re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", identifier)
        username = re.fullmatch(r'[A-Za-z0-9_.-]{3,32}', identifier)
        label = nickname or ('Sportif' if email else identifier)
        password = request.form.get('password','')
        confirm = request.form.get('confirm','')
        if not (email or username):
            flash('Saisis une adresse mail valide ou un identifiant de 3 à 32 lettres, chiffres, points ou tirets.')
        elif len(label) > 32 or not label.isprintable() or '@' in label:
            flash('Choisis un pseudo de 32 caractères maximum, sans adresse mail.')
        elif not 10 <= len(password) <= 128 or password != confirm:
            flash('Le mot de passe doit comporter 10 à 128 caractères et correspondre à la confirmation.')
        else:
            hashed = generate_password_hash(password)
            with db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                first = conn.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 0
                legacy = first and (PROFILES/'legacy'/'journal.bin').exists()
                profile_id = 'legacy' if legacy else uuid.uuid4().hex
                try:
                    conn.execute('INSERT INTO accounts VALUES (?,?,?,?)', (identifier.lower(), label, hashed, profile_id))
                    profile = PROFILES/profile_id
                    profile.mkdir(parents=True, exist_ok=True)
                    if not (profile/'settings.bin').exists():
                        write_private(profile/'settings.bin', default_settings(legacy))
                    conn.commit()
                except sqlite3.IntegrityError:
                    conn.rollback()
                    flash('Cet identifiant existe déjà sur ce PC.')
                    return render_template('auth.html', mode='register', legacy=first and (PROFILES/'legacy'/'journal.bin').exists())
            set_login({'identifier': identifier.lower()})
            if legacy:
                flash('Ton historique Coach42 et ta session Garmin ont été rattachés à ton compte.')
            return redirect(url_for('home'))
    return render_template('auth.html', mode='register', legacy=first and (PROFILES/'legacy'/'journal.bin').exists())


@app.post('/deconnexion')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.context_processor
def landscape():
    photos = ['coast.png'] + sorted(p.name for p in (APP_PATH/'static').glob('*.jpg'))
    now = datetime.now()
    days = ['lundi','mardi','mercredi','jeudi','vendredi','samedi','dimanche']
    today_label = f"{days[now.weekday()].capitalize()} {now.day} {MONTHS[now.month-1].lower()} {now.year}"
    return dict(landscape=photos[(date.today()-date(2026,12,22)).days % len(photos)], forecast_weeks=forecast_weeks, now=now, today_label=today_label)


@app.post('/lieu')
def location():
    profile = current_profile()
    try:
        if 'choice' in request.form:
            choices = session.pop('cities', [])
            index = int(request.form['choice'])
            if not 0 <= index < len(choices):
                raise ValueError()
            write_private(profile/'place.bin',choices[index])
            return {'saved':True}
        session['cities'] = cities(request.form)
        return {'cities':[p['name']+' ('+p['code']+')' for p in session['cities']]}
    except (ValueError, KeyError, RequestException):
        return {'error':'Recherche indisponible. Vérifie la commune et réessaie.'}, 400


@app.get('/local/<kind>')
def local_info(kind):
    place = read_private(current_profile()/'place.bin')
    if not place:
        abort(404)
    try:
        if kind == 'meteo':
            return weather(*place['coords'],int(time.time()/900))
        if kind == 'courses':
            ctx = context()
            plan = training(ctx['journal'],ctx['settings'],feedback=ctx['feedback'])
            return races(place,ctx['journal'],plan,ctx['settings'])
    except (ValueError, TypeError, KeyError, RequestException, StopIteration):
        return {'error':'Service indisponible'},503
    abort(404)


def context():
    profile = current_profile()
    journal = read_private(profile/'journal.bin', empty_journal())
    settings = read_private(profile/'settings.bin', default_settings())
    status = read_private(profile/'status.bin', {'message':'Garmin en attente de connexion', 'state':'idle'})
    return {'account': account(), 'profile': profile, 'journal': journal, 'settings': settings, 'status': status,
            'connected': (profile/'session.bin').exists(), 'running': job_active(profile), 'runs': recent_runs(journal),
            'feedback': read_private(profile/'feedback.bin', {}), 'place':read_private(profile/'place.bin')}


def page(section, **extra):
    return render_template('page.html', section=section, **(context() | extra))


@app.get('/')
def home():
    ctx = context()
    plan = training(ctx['journal'], ctx['settings'], feedback=ctx['feedback'])
    last = ctx['runs'][0] if ctx['runs'] else None
    return render_template('page.html', section='today', **ctx, plan=plan, latest=last, bilan=daily_summary(ctx['journal']))


@app.get('/programme')
def programme():
    ctx = context()
    try:
        model = coach_model()
    except (OSError, ValueError):
        model = None
    return render_template('page.html', section='programme', **ctx, plan=training(ctx['journal'],ctx['settings'],feedback=ctx['feedback']),
                           latest=ctx['runs'][0] if ctx['runs'] else None, chat=read_private(ctx['profile']/'coach.bin', []), model=model)


@app.get('/activites')
def activities():
    ctx = context()
    days = sorted(ctx['journal']['days'].values(), key=lambda row: row['date'], reverse=True)
    return render_template('page.html', section='activities', **ctx, days=days)


def selected_activity(identifier):
    profile = current_profile()
    activity = read_private(profile/'journal.bin', empty_journal())['runs'].get(identifier)
    if not activity:
        abort(404)
    route = read_private(route_path(profile, identifier), {'points':[], 'metrics':[]})
    return profile, activity, route


@app.get('/carte')
def map_page():
    ctx = context()
    if ctx['runs']:
        return redirect(url_for('activity', identifier=ctx['runs'][0][0]))
    return render_template('page.html', section='map', **ctx, activity=None, route={'points':[], 'metrics':[]})


@app.get('/activites/<identifier>')
def activity(identifier):
    _, run, route = selected_activity(identifier)
    return page('map', activity=run, activity_id=identifier, route=route, masked=trim_route(route['points']))


@app.post('/activites/<identifier>/ressenti')
def activity_feedback(identifier):
    profile, run, _ = selected_activity(identifier)
    try:
        effort = int(request.form.get('effort','0'))
        fatigue = request.form.get('fatigue','unknown')
        sleep = request.form.get('sleep','unknown')
        pain = request.form.get('pain','unknown')
        if not 0 <= effort <= 10 or fatigue not in ('unknown','good','normal','tired') or sleep not in ('unknown','good','normal','poor') or pain not in ('unknown','none','discomfort','pain'):
            raise ValueError()
    except (ValueError,TypeError):
        flash('Vérifie les réponses de ton bilan de séance.')
        return redirect(url_for('activity',identifier=identifier))
    entry = {'effort':effort,'fatigue':fatigue,'sleep':sleep,'pain':pain,'recorded':datetime.now().isoformat(timespec='seconds')}
    feedback = read_private(profile/'feedback.bin', {})
    feedback[identifier] = entry
    write_private(profile/'feedback.bin', feedback)
    if pain == 'pain' and 0 <= (date.today()-run_date(run)).days <= 2:
        settings = read_private(profile/'settings.bin', default_settings())
        settings['pain'] = True
        write_private(profile/'settings.bin', settings)
        flash('Douleur signalée : les prochaines courses sont suspendues. Le profil permet de déclarer la reprise quand elle est adaptée.')
    else:
        flash('Bilan de séance enregistré. Le programme a été recalculé.')
    return redirect(url_for('programme'))


jobs = set()
job_lock = threading.Lock()


def job_active(profile):
    with job_lock:
        return profile.name in jobs


def start_job(profile, activity_id=None):
    with job_lock:
        if profile.name in jobs:
            return False
        jobs.add(profile.name)
    def work():
        try:
            synchronize(profile, activity_id=activity_id)
        except Exception:
            pass
        finally:
            with job_lock:
                jobs.discard(profile.name)
    threading.Thread(target=work, daemon=True).start()
    return True


@app.post('/synchroniser')
def sync():
    profile = current_profile()
    if not (profile/'session.bin').exists():
        flash('Connecte d’abord ton compte Garmin.')
    elif start_job(profile):
        flash('Synchronisation démarrée. Le tableau se mettra à jour à la fin.')
    else:
        flash('Une synchronisation est déjà en cours.')
    return redirect(url_for('home'))


@app.get('/etat')
def status():
    profile = current_profile()
    state = read_private(profile/'status.bin', {})
    return {'active':job_active(profile), 'status':state}


@app.post('/garmin')
def garmin_connect():
    profile = current_profile()
    if job_active(profile):
        flash('Attends la fin de la synchronisation en cours.')
    else:
        subprocess.Popen([str(Path(sys.executable).with_name('python.exe')), str(APP_PATH/'garmin_service.py'), str(profile)],
                         creationflags=subprocess.CREATE_NEW_CONSOLE, cwd=APP_PATH)
        flash('Fenêtre Garmin ouverte. Saisis tes identifiants dans la fenêtre locale puis recharge SPORTEL.')
    return redirect(url_for('home'))


@app.post('/activites/<identifier>/gps')
def fetch_route(identifier):
    profile, _, _ = selected_activity(identifier)
    if not (profile/'session.bin').exists():
        flash('Connecte Garmin pour charger ce parcours.')
    elif start_job(profile, identifier):
        flash('Importation du parcours démarrée.')
    else:
        flash('Une synchronisation est déjà en cours.')
    return redirect(url_for('activity', identifier=identifier))


@app.post('/activites/<identifier>/partager')
def share(identifier):
    profile, run, route = selected_activity(identifier)
    transfer = export_activity(account()['label'], run, route['points'], request.form.get('map') == 'yes')
    transfer['id'] = hmac.new(secret.encode(), f'{profile.name}:{identifier}'.encode(), 'sha256').hexdigest()[:32]
    return Response(json.dumps(transfer, ensure_ascii=False), mimetype='application/json', headers={'Content-Disposition': 'attachment; filename="sportel-sortie-' + run['date'][:10] + '.sportel"'})


@app.get('/amis')
def friends():
    ctx = context()
    shares = read_private(ctx['profile']/'friends.bin', [])
    month = date.today().strftime('%Y-%m')
    own = sum(r.get('km') or 0 for _, r in ctx['runs'] if r['date'].startswith(month))
    others = sum(s.get('km') or 0 for s in shares if s['date'].startswith(month))
    return render_template('page.html', section='friends', **ctx, shares=shares, own_km=own, friend_km=others)


@app.post('/amis/importer')
def import_share():
    profile = current_profile()
    uploaded = request.files.get('share')
    try:
        if not uploaded:
            raise ValueError('Sélectionne un fichier .sportel.')
        transfer = validate_transfer(json.load(uploaded))
        shares = read_private(profile/'friends.bin', [])
        existing = next((i for i, item in enumerate(shares) if transfer.get('id') and item.get('id') == transfer['id']), None)
        if existing is not None:
            shares[existing] = transfer
            write_private(profile/'friends.bin', shares)
            flash('Sortie partagée actualisée.')
        elif transfer not in shares:
            shares.insert(0, transfer)
            write_private(profile/'friends.bin', shares)
            flash('Sortie ajoutée à ton espace amis.')
        else:
            flash('Cette sortie est déjà présente.')
    except (ValueError, UnicodeError, TypeError, RecursionError):
        flash('Ce fichier ne contient pas une activité SPORTEL valide.')
    return redirect(url_for('friends'))


@app.get('/amis/comparer/<int:index>')
def compare(index):
    ctx = context()
    shares = read_private(ctx['profile']/'friends.bin', [])
    if index >= len(shares):
        abort(404)
    other = shares[index]
    identifier = request.args.get('course') or (ctx['runs'][0][0] if ctx['runs'] else '')
    own = ctx['journal']['runs'].get(identifier)
    route = read_private(route_path(ctx['profile'], identifier), {'points':[]}) if own else {'points':[]}
    return render_template('page.html', section='compare', **ctx, own=own, other=other, route=route, own_id=identifier, index=index)


@app.route('/profil', methods=['GET','POST'])
def settings():
    profile = current_profile()
    if request.method == 'POST':
        try:
            goal = request.form.get('goal')
            if goal not in ('Marathon','Semi-marathon','10 km','5 km','Forme générale'):
                raise ValueError()
            target = date.fromisoformat(request.form.get('target',''))
            days = sorted(set(int(x) for x in request.form.getlist('days')))
            challenge = int(request.form.get('challenge',100))
            if target < date.today() or not 1 <= len(days) <= 5 or any(not 0 <= d <= 6 for d in days) or not 1 <= challenge <= 2000:
                raise ValueError()
            old = read_private(profile/'settings.bin', default_settings())
            started = old.get('started',date.today().isoformat()) if old['target']==target.isoformat() and old['goal']==goal else date.today().isoformat()
            data = {'goal':goal,'target':target.isoformat(),'started':started,'days':days,'recovery':request.form.get('recovery')=='yes','pain':request.form.get('pain')=='yes','challenge':challenge}
            write_private(profile/'settings.bin', data)
            flash('Programme adapté à tes préférences.')
            return redirect(url_for('programme'))
        except (ValueError, TypeError):
            flash('Vérifie la date, les jours choisis et la distance du défi.')
    return page('settings')


OLLAMA = 'http://127.0.0.1:11434'
COACH_MODELS = ['ministral-3:8b', 'ministral-3:3b', 'qwen3:8b', 'qwen3:4b', 'qwen2.5:7b', 'llama3.1:8b', 'gemma3:4b', 'qwen2.5:3b']
_ollama_start_lock = threading.Lock()


def coach_model():
    """Best installed local model, in order of preference; None without Ollama."""
    def installed_models():
        with urlopen(OLLAMA+'/api/tags', timeout=3) as response:
            return {m.get('name') for m in json.load(response).get('models', [])}

    try:
        installed = installed_models()
    except OSError:
        with _ollama_start_lock:
            try:
                installed = installed_models()
            except OSError:
                executable = Path(os.environ.get('LOCALAPPDATA', ''))/'Programs'/'Ollama'/'ollama.exe'
                executable = str(executable) if executable.is_file() else shutil.which('ollama')
                if not executable:
                    raise
                subprocess.Popen([executable, 'serve'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                for _ in range(20):
                    time.sleep(.5)
                    try:
                        installed = installed_models()
                        break
                    except OSError:
                        pass
                else:
                    raise OSError('Ollama ne démarre pas.')
    return next((m for m in COACH_MODELS if m in installed or m+':latest' in installed), None)


COACH_SYSTEM = """Tu es le coach de course à pied personnel de SPORTEL. Tu parles français, tu tutoies, tu es naturel, attentif et concret (8 lignes au maximum, sauf si on te demande plus).
Règles impératives :
- Réponds d'abord à la question posée. Tiens compte du programme, des mesures, des messages précédents et de ce que la personne vient de te dire (course prévue, travail, fêtes, famille, fatigue). N'invente aucun chiffre ni événement.
- Vérifie le jour et la séance concernés avant de conseiller. Si la personne annonce une course alors que le programme indique repos ou récupération, dis clairement que cette course n'est pas dans le plan et demande sa distance et si c'est une compétition ou une sortie. Ne propose aucune séance de course ce jour-là avant d'avoir clarifié.
- Propose une adaptation précise et réaliste à ses contraintes, sans jugement sur les repas ou les fêtes. Pose une seule question utile au maximum. N'aborde pas la nourriture si la personne n'en parle pas. Évite de répéter un conseil générique déjà donné.
- Les fêtes et événements personnels ne sont pas automatiquement inscrits dans le programme. Si la personne en parle, reconnais-le et aide-la à choisir un ajustement ; ne prétends pas que le programme a déjà changé. Cette discussion donne des conseils, elle ne modifie pas les séances affichées.
- Le programme est une limite de sécurité : un jour de repos reste sans course, et pour un jour de course ne propose jamais une durée ou une intensité supérieure à celle prévue ni de volume en plus. Tu peux raccourcir, alléger, remplacer par de la marche ou déplacer une séance de course prévue dans la semaine, sans dépasser le volume total. N'invente pas de seuil de fréquence cardiaque.
- Explique tes conseils avec les signaux fournis (sommeil, FC au repos, VFC, ressenti).
- En cas de douleur : conseille d'arrêter la course, de demander un avis professionnel et de cocher la douleur dans « Mon profil ».
- Tu n'es pas médecin et tu ne poses pas de diagnostic.
- Écris en texte simple, sans Markdown (pas d'astérisques ni de titres)."""
PAIN_WORDS = re.compile(r"douleur|j.ai mal|mal (?:au|à|aux)|bless|tendinite|entorse|g[eê]ne", re.I)


def coach_reply(history, facts):
    model = coach_model()
    if not model:
        raise LookupError('no model')
    messages = [{'role':'system','content':COACH_SYSTEM+'\n\nDONNÉES DU COUREUR (calculées par SPORTEL, fiables) :\n'+facts}]
    messages += [{'role':m['role'],'content':m['content']} for m in history[-12:]]
    body = json.dumps({'model':model,'messages':messages,'stream':False,'options':{'temperature':0.4,'num_predict':450}}).encode()
    with urlopen(Request(OLLAMA+'/api/chat', data=body, headers={'Content-Type':'application/json'}), timeout=240) as response:
        text = json.load(response)['message']['content']
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.S)
    text = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda m: m.group(1) or m.group(2), text)  # plain-text chat: drop Markdown bold
    text = re.sub(r'(?<![\w*])\*(\S[^*\n]*?)\*(?![\w*])', r'\1', text)  # and italics
    return re.sub(r'^#+\s*', '', text, flags=re.M).strip(), model


def coach_guard(reply, limit, message):
    """Safety notes the AI cannot remove: duration ceiling and pain advice."""
    notes = []
    if any(int(n) > limit for n in re.findall(r'(\d{2,3})\s*(?:min|minutes)\b', reply)):
        notes.append(f'Rappel SPORTEL : cette semaine, aucune séance ne dépasse {limit} min.' if limit else
                     'Rappel SPORTEL : le programme ne prévoit pas de course pour l’instant.')
    if PAIN_WORDS.search(message):
        notes.append('En cas de douleur : arrête la course, demande un avis professionnel et coche « douleur » dans Mon profil pour suspendre le programme.')
    return reply + ''.join('\n\n'+n for n in notes)


def coach_schedule_reply(message, plan, now=None):
    """Clarify a race the runner mentions on a day the plan reserves for rest."""
    if not re.search(r'\bdemain\b', message, re.I) or not re.search(r'\b(course|courir|séance)\b', message, re.I):
        return None
    tomorrow = (now or date.today()) + timedelta(days=1)
    day = next((item for item in plan['days'] if item['date'] == tomorrow.isoformat()), None)
    if not day or day['minutes'] or day['kind'] not in {'Repos', 'Récupération'}:
        return None
    reply = (f"Tu as raison de me le signaler : ton programme affiche {day['kind'].lower()} demain "
             f"{tomorrow.strftime('%d/%m')}, alors que tu me dis avoir une course. "
             "Je ne connais pas encore cet événement. Est-ce une compétition ou une sortie prévue, et quelle distance ? "
             "Avec ces détails, je pourrai te conseiller quoi alléger dans le reste de la semaine, selon ta récupération.")
    if re.search(r'fêtes|no[eë]l|nouvel an', message, re.I):
        reply += " Pour les fêtes, on adapte les jours de course à tes disponibilités et à ton sommeil, sans chercher à rattraper une séance."
    return reply


@app.get('/coach')
def coach_page():
    return redirect(url_for('programme', _anchor='coach'))


@app.post('/coach/message')
def coach_message():
    ctx = context()
    text = request.form.get('message', '').strip()
    if not 1 <= len(text) <= 1000:
        return {'error':'Écris un message de 1 à 1000 caractères.'}, 400
    plan = training(ctx['journal'], ctx['settings'], feedback=ctx['feedback'])
    facts = coach_facts(ctx['journal'], ctx['settings'], plan, ctx['feedback'])
    path = ctx['profile']/'coach.bin'
    chat = read_private(path, [])
    try:
        reply = coach_schedule_reply(text, plan)
        if reply:
            model = 'SPORTEL'
        else:
            reply, model = coach_reply(chat+[{'role':'user','content':text}], facts)
        if not reply:
            raise ValueError('empty')
    except LookupError:
        return {'error':'Le modèle du coach IA n’est pas installé. Relance SPORTEL-Installer.exe et choisis O pour l’installer.', 'advice':plan['advice']}, 503
    except (OSError, ValueError, KeyError, TypeError):
        return {'error':'Le coach IA ne répond pas. Vérifie qu’Ollama est ouvert, puis réessaie.', 'advice':plan['advice']}, 503
    ran = [r.get('minutes') or 0 for _, r in ctx['runs'][:1]]
    reply = coach_guard(reply, round(max([d['minutes'] for d in plan['days']] + ran)), text)
    stamp = datetime.now().isoformat(timespec='seconds')
    chat += [{'role':'user','content':text,'time':stamp}, {'role':'assistant','content':reply,'time':stamp,'model':model}]
    write_private(path, chat[-40:])
    return {'reply':reply, 'model':model}


@app.post('/coach/effacer')
def coach_clear():
    write_private(current_profile()/'coach.bin', [])
    flash('Discussion effacée.')
    return redirect(url_for('programme', _anchor='coach'))


def auto_sync():
    while True:
        for profile in PROFILES.iterdir():
            if profile.is_dir() and (profile/'session.bin').exists():
                state = read_private(profile/'status.bin', {})
                try:
                    due = datetime.now() - datetime.fromisoformat(state.get('last_full_attempt', state['time'])) >= timedelta(hours=2)
                except (KeyError, ValueError):
                    due = True
                if due:
                    start_job(profile)
        time.sleep(60)


if __name__ == '__main__':
    from waitress import serve
    threading.Thread(target=auto_sync, daemon=True).start()
    serve(app, host='127.0.0.1', port=18742, threads=6)
