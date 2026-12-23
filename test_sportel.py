import io
import json
import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

TEST_ROOT = tempfile.TemporaryDirectory(prefix='sportel-test-')
os.environ['SPORTEL_DATA'] = TEST_ROOT.name

from app import app, db, PROFILES  # noqa: E402
from core import daily_summary, default_settings, export_activity, read_private, training, validate_transfer, write_private  # noqa: E402


def csrf_from(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data).group(1).decode()


class SportelTests(unittest.TestCase):
    def test_email_registration_and_login(self):
        client = app.test_client()
        page = client.get('/inscription')
        self.assertNotIn(b'<small>v2.0</small>', page.data)
        token = csrf_from(page)
        address = 'Runner+test@Example.fr'
        rejected = client.post('/inscription', data={'csrf':token,'identifier':address,'password':'Strong-Password3','confirm':'wrong'})
        self.assertIn(address.encode(), rejected.data)
        self.assertNotIn(b'Strong-Password3', rejected.data)
        response = client.post('/inscription', data={'csrf':token,'identifier':address,'password':'Strong-Password3','confirm':'Strong-Password3'})
        self.assertEqual(response.status_code,302)
        with db() as conn:
            row = conn.execute('SELECT label FROM accounts WHERE identifier=?', (address.lower(),)).fetchone()
        self.assertEqual(row['label'], 'Sportif')
        token = csrf_from(client.get('/'))
        client.post('/deconnexion', data={'csrf':token})
        token = csrf_from(client.get('/connexion'))
        self.assertEqual(client.post('/connexion', data={'csrf':token,'identifier':address.upper(),'password':'Strong-Password3'}).status_code,302)

    def test_account_isolation_and_sharing(self):
        client = app.test_client()
        self.assertEqual(client.get('/').status_code, 302)
        register = client.get('/inscription')
        token = csrf_from(register)
        self.assertEqual(client.post('/inscription', data={'identifier':'runner1','password':'Strong-Password1','confirm':'Strong-Password1'}).status_code, 400)
        self.assertEqual(client.post('/inscription', data={'csrf':token,'identifier':'runner1','password':'Strong-Password1','confirm':'Strong-Password1'}).status_code, 302)
        with db() as conn:
            row = conn.execute('SELECT * FROM accounts WHERE identifier=?', ('runner1',)).fetchone()
        self.assertTrue(row['password'].startswith('scrypt:'))
        profile = PROFILES/row['profile']
        today = date.today().isoformat()
        run = {'date':today+' 10:00','km':8.4,'minutes':48,'bpm':140,'Dplus_m':40}
        journal = {'days':{today:{'date':today,'repos_bpm':52,'sommeil_h':7.5,'VFC_ms':40}}, 'runs':{'123':run}}
        write_private(profile/'journal.bin',journal)
        points = [[48.0,-3.0,12,2,0],[48.01,-3.0,15,3,1110],[48.02,-3.0,20,3,2220],[48.03,-3.0,12,2,3330]]
        write_private(profile/'routes'/'123.bin', {'points':points,'metrics':[[0,120,2.4,12],[100,130,2.5,15]]})
        for endpoint in ['/', '/programme','/activites','/carte','/activites/123','/amis','/profil']:
            response = client.get(endpoint, follow_redirects=True)
            self.assertEqual(response.status_code, 200, endpoint)
            self.assertIn(b'SPORTEL',response.data)
        self.assertIn(b'8,4',client.get('/activites').data)
        token = csrf_from(client.get('/activites/123'))
        exported = client.post('/activites/123/partager',data={'csrf':token,'map':'yes'})
        transfer = json.loads(exported.data)
        self.assertEqual(transfer['segments'], [[[48.01,-3.0],[48.02,-3.0]]])
        self.assertFalse(any(key in transfer for key in ('bpm','session','profile','password')))
        response = client.post('/activites/123/ressenti', data={'csrf':token,'effort':8,'fatigue':'tired','sleep':'poor','pain':'pain'}, follow_redirects=True)
        self.assertEqual(response.status_code,200)
        self.assertTrue(read_private(profile/'settings.bin')['pain'])
        self.assertEqual(read_private(profile/'feedback.bin')['123']['effort'],8)
        self.assertIn(b'programme',response.data)
        self.assertEqual(client.post('/deconnexion',data={'csrf':token}).status_code,302)
        token = csrf_from(client.get('/inscription'))
        self.assertEqual(client.post('/inscription',data={'csrf':token,'identifier':'runner2','password':'Strong-Password2','confirm':'Strong-Password2'}).status_code,302)
        self.assertNotIn(b'8,4',client.get('/activites').data)
        self.assertEqual(client.get('/activites/123').status_code,404)
        token = csrf_from(client.get('/amis'))
        response = client.post('/amis/importer',data={'csrf':token,'share':(io.BytesIO(exported.data),'course.sportel')},content_type='multipart/form-data',follow_redirects=True)
        self.assertIn(b'runner1',response.data)
        self.assertEqual(client.get('/amis/comparer/0').status_code,200)
        self.assertEqual(client.post('/deconnexion',data={'csrf':token}).status_code,302)
        token = csrf_from(client.get('/connexion'))
        self.assertEqual(client.post('/connexion',data={'csrf':token,'identifier':'runner1','password':'bad'}).status_code,200)
        self.assertEqual(client.post('/connexion',data={'csrf':token,'identifier':'runner1','password':'Strong-Password1'}).status_code,302)
        self.assertIn(b'8,4',client.get('/activites').data)

    def test_plan_and_safe_transfer(self):
        today = date.today()
        settings = default_settings()
        settings['days'] = [today.weekday()]
        journal = {'days':{},'runs':{}}
        result = training(journal,settings,today)
        self.assertLessEqual(result['current']['minutes'],25)
        settings['pain'] = True
        self.assertEqual(training(journal,settings,today)['current']['minutes'],0)
        invalid = {'format':'sportel-activity-1','author':'test','date':today.isoformat(),'km':5,'segments':[[[999,0],[48,0]]]}
        with self.assertRaises(ValueError):
            validate_transfer(invalid)

    def test_program_reacts_to_session_and_sleep(self):
        now = date(2026, 3, 2)
        settings = default_settings()
        settings.update(days=[0,2,4], recovery=False, target='2026-12-01', started=now.isoformat())
        healthy = {str(now-timedelta(days=i)):{'date':str(now-timedelta(days=i)), 'repos_bpm':50, 'sommeil_h':8, 'VFC_ms':50} for i in range(8)}
        runs = {str(i):{'date':str(now-timedelta(days=i*2))+' 09:00','minutes':35,'km':6} for i in range(1,10)}
        journal = {'days':healthy,'runs':runs}
        before = training(journal, settings, now)
        self.assertEqual(len(before['days']),7)
        journal['runs']['100'] = {'date':str(now)+' 10:00','minutes':40,'km':7}
        good = training(journal,settings,now,{'100':{'effort':4,'fatigue':'good','sleep':'good','pain':'none'}})
        tired = training(journal,settings,now,{'100':{'effort':8,'fatigue':'tired','sleep':'poor','pain':'none'}})
        self.assertTrue(good['current']['actual'])
        self.assertLess(tired['week_budget'], good['week_budget'])
        self.assertEqual(tired['days'][2]['kind'],'Récupération')
        self.assertLess(sum(day['minutes'] for day in tired['days'] if not day['actual']),sum(day['minutes'] for day in good['days'] if not day['actual']))
        journal['days'][str(now)] = {'date':str(now),'repos_bpm':60,'sommeil_h':4,'VFC_ms':30}
        summary = daily_summary(journal,now)
        self.assertEqual(summary['reference']['repos_bpm'],50)
        self.assertGreaterEqual(len(summary['alerts']),3)
        self.assertEqual(summary['recovery'],'À surveiller')


class TrainingRulesTests(unittest.TestCase):
    """Rules of core.training() on a steady runner: 3 × 60 min per week for 4 weeks."""
    NOW = date(2026, 3, 2)  # a Monday, so the whole week is still ahead

    def setUp(self):
        now = self.NOW
        self.days = {str(now-timedelta(days=i)): {'date':str(now-timedelta(days=i)),'repos_bpm':50,'sommeil_h':8,'VFC_ms':50,'stress':20} for i in range(15)}
        offsets = [o+7*k for k in range(4) for o in (3, 5, 7)]  # Fri, Wed, Mon of each past week
        self.runs = {str(1000+o): {'date':str(now-timedelta(days=o))+' 09:00','minutes':60,'km':10} for o in offsets}
        self.newest = '1003'
        self.settings = default_settings()
        self.settings.update(days=[0,2,5], recovery=False, pain=False, started=str(now-timedelta(weeks=4)), target=str(now+timedelta(weeks=30)))

    def plan(self, feedback=None, **settings):
        return training({'days':self.days,'runs':self.runs}, self.settings | settings, self.NOW, feedback)

    def test_phase_follows_target_and_recovery(self):
        now = self.NOW
        self.assertEqual(self.plan()['phase'], 'Fondation')
        self.assertEqual(self.plan(target=str(now+timedelta(weeks=8)))['phase'], 'Préparation spécifique')
        self.assertEqual(self.plan(target=str(now+timedelta(weeks=2)))['phase'], 'Affûtage')
        self.assertEqual(self.plan(recovery=True)['phase'], 'Reprise')
        self.runs = {}
        self.assertEqual(self.plan()['phase'], 'Reprise')

    def test_week_respects_budget_and_long_run(self):
        result = self.plan()
        self.assertEqual(result['baseline'], 180)
        self.assertLessEqual(result['planned'], result['week_budget'])
        kinds = [day['kind'] for day in result['days']]
        self.assertEqual(kinds, ['Endurance facile','Repos','Endurance facile','Repos','Repos','Sortie longue','Repos'])
        long_run = result['days'][5]['minutes']
        self.assertGreater(long_run, result['days'][0]['minutes'])
        self.assertLessEqual(long_run, 60*1.05+5)  # capped by the recent longest run

    def test_quality_session_needs_every_green_light(self):
        target = str(self.NOW+timedelta(weeks=8))
        good = {self.newest: {'effort':4,'fatigue':'good','sleep':'good','pain':'none'}}
        calm = self.plan(good, target=target)
        self.assertEqual(calm['days'][0]['kind'], 'Endurance soutenue')
        self.assertEqual(self.plan(target=target)['days'][0]['kind'], 'Endurance facile')
        hard = {self.newest: {'effort':7,'fatigue':'good','sleep':'good','pain':'none'}}
        self.assertEqual(self.plan(hard, target=target)['days'][0]['kind'], 'Endurance facile')
        self.days[str(self.NOW)]['repos_bpm'] = 60  # +10 bpm over the usual 50
        alerted = self.plan(good, target=target)
        self.assertIn('FC au repos élevée par rapport à ton historique', alerted['alerts'])
        self.assertEqual(alerted['days'][0]['kind'], 'Récupération')
        self.assertLess(alerted['week_budget'], calm['week_budget'])

    def test_partial_data_shortens_and_flattens_sessions(self):
        full = self.plan()
        del self.days[str(self.NOW)]
        partial = self.plan()
        self.assertEqual(partial['recovery'], 'Données partielles')
        self.assertEqual(partial['days'][5]['minutes'], partial['days'][2]['minutes'])
        self.assertLess(partial['days'][2]['minutes'], full['days'][2]['minutes'])

    def test_no_session_after_target_or_day_after_a_run(self):
        result = self.plan(target=str(self.NOW+timedelta(days=3)))
        self.assertEqual((result['days'][5]['kind'], result['days'][5]['minutes']), ('Repos', 0))
        self.runs['999'] = {'date':str(self.NOW-timedelta(days=1))+' 09:00','minutes':30,'km':5}
        self.assertEqual(self.plan()['days'][0]['kind'], 'Récupération')



class CoachModelTests(unittest.TestCase):
    def installed(self, *names):
        from unittest import mock
        payload = io.BytesIO(json.dumps({'models':[{'name':n} for n in names]}).encode())
        return mock.patch('app.urlopen', return_value=payload)

    def test_prefers_best_installed_model(self):
        from app import coach_model
        with self.installed('qwen2.5:3b', 'gemma3:4b', 'ministral-3:3b'):
            self.assertEqual(coach_model(), 'ministral-3:3b')
        with self.installed('llama3.1:8b', 'qwen2.5:7b'):
            self.assertEqual(coach_model(), 'qwen2.5:7b')
        with self.installed('mistral:latest'):
            self.assertIsNone(coach_model())

    def test_restarts_installed_ollama_when_service_is_off(self):
        from app import coach_model
        from unittest import mock
        models = io.BytesIO(json.dumps({'models':[{'name':'ministral-3:8b'}]}).encode())
        with mock.patch('app.urlopen', side_effect=[OSError(), OSError(), models]), \
             mock.patch('app.Path.is_file', return_value=False), \
             mock.patch('app.shutil.which', return_value='ollama.exe'), \
             mock.patch('app.subprocess.Popen') as launch, mock.patch('app.time.sleep'):
            self.assertEqual(coach_model(), 'ministral-3:8b')
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0], ['ollama.exe', 'serve'])



class CoachChatTests(unittest.TestCase):
    def test_facts_carry_signals_plan_and_feelings(self):
        from core import coach_facts
        now = date(2026, 3, 2)
        settings = default_settings(True)
        days = {str(now-timedelta(days=i)): {'date':str(now-timedelta(days=i)),'repos_bpm':50,'sommeil_h':7.5,'VFC_ms':50} for i in range(1, 10)}
        days[str(now)] = {'date':str(now),'repos_bpm':60,'sommeil_h':5,'VFC_ms':30}
        journal = {'days':days,'runs':{'7':{'date':str(now-timedelta(days=1))+' 09:00','km':6,'minutes':33}}}
        feedback = {'7':{'effort':7,'fatigue':'tired','sleep':'poor','pain':'none'}}
        facts = coach_facts(journal, settings, training(journal, settings, now, feedback), feedback, now)
        for expected in ['Aujourd’hui : Lun 02/03/2026', 'VFC plus basse que d’habitude', 'Sommeil court', 'FC au repos 60 bpm (habituellement 50)',
                         '(aujourd’hui)', 'effort 7/10', 'fatigue : fatigue inhabituelle', 'Douleur déclarée dans le profil : non']:
            self.assertIn(expected, facts)

    def test_guard_adds_ceiling_and_pain_notes(self):
        from app import coach_guard
        self.assertEqual(coach_guard('Fais 20 min faciles.', 25, 'Je fais quoi ?'), 'Fais 20 min faciles.')
        self.assertIn('aucune séance ne dépasse 25 min', coach_guard('Tente 60 minutes.', 25, 'ok'))
        self.assertIn('avis professionnel', coach_guard('Repos.', 25, "J'ai mal au genou"))

    def test_coach_asks_about_unplanned_race_and_holidays(self):
        from app import coach_schedule_reply
        now = date(2026, 12, 22)
        plan = {'days': [{'date':'2026-12-23','kind':'Repos','minutes':0}]}
        reply = coach_schedule_reply("J'ai une course demain, et les fêtes ?", plan, now)
        self.assertIn('repos demain 23/12', reply)
        self.assertIn('quelle distance', reply)
        self.assertIn('Pour les fêtes', reply)
        self.assertIsNone(coach_schedule_reply('Comment va mon sommeil ?', plan, now))

    def test_message_route_saves_chat_and_handles_missing_ai(self):
        from unittest import mock
        client = app.test_client()
        token = csrf_from(client.get('/inscription'))
        client.post('/inscription', data={'csrf':token,'identifier':'coachuser','password':'Strong-Password9','confirm':'Strong-Password9'})
        self.assertTrue(client.get('/coach').headers['Location'].endswith('/programme#coach'))
        page = client.get('/programme')
        self.assertIn('Parle à ton coach', page.get_data(as_text=True))
        self.assertNotIn('>Mon coach<', page.get_data(as_text=True))
        token = csrf_from(page)
        with mock.patch('app.coach_model', return_value=None):
            missing = client.post('/coach/message', data={'csrf':token,'message':'Salut'})
        self.assertEqual(missing.status_code, 503)
        self.assertIn('SPORTEL-Installer.exe', missing.get_json()['error'])
        reply = io.BytesIO(json.dumps({'message':{'content':'<think>x</think>**Repos** aujourd’hui, puis 90 min dimanche. *Écoute-toi.*'}}).encode())
        with mock.patch('app.coach_model', return_value='ministral-3:8b'), mock.patch('app.urlopen', return_value=reply) as call:
            answer = client.post('/coach/message', data={'csrf':token,'message':'Je fais quoi ?'}).get_json()
        sent = json.loads(call.call_args[0][0].data)
        self.assertIn('DONNÉES DU COUREUR', sent['messages'][0]['content'])
        self.assertTrue(answer['reply'].startswith('Repos aujourd’hui'))
        self.assertIn('Rappel SPORTEL', answer['reply'])
        self.assertIn('dimanche. Écoute-toi.', answer['reply'])
        self.assertIn('Repos aujourd', client.get('/programme').get_data(as_text=True))
        self.assertEqual(client.post('/coach/message', data={'message':'x'}).status_code, 400)
        friends = client.get('/amis').get_data(as_text=True)
        self.assertIn('https://github.com/vinc-bou/sportel', friends)
        self.assertEqual(client.get('/static/invite-qr.png').status_code, 200)


if __name__ == '__main__':
    unittest.main()
