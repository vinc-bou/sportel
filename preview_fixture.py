"""Synthetic browser smoke-test server; never use the production data directory."""
import math
import os
from datetime import date, timedelta
from pathlib import Path

if 'SPORTEL_DATA' not in os.environ or 'sportel-browser-check' not in os.environ['SPORTEL_DATA']:
    raise RuntimeError('A dedicated browser test directory is required.')

from app import app, PROFILES
from core import default_settings, write_private
from waitress import serve

profile = PROFILES/'legacy'
today = date.today()
days = {}
for offset in range(28):
    day = (today-timedelta(days=offset)).isoformat()
    days[day] = {'date':day,'repos_bpm':52+offset%4,'sommeil_h':7.4,'VFC_ms':42,'pas':7000}
runs = {}
for i in range(10):
    day = (today-timedelta(days=1+i*3)).isoformat()
    runs[str(1000+i)] = {'date':day+' 10:00','km':8.4,'minutes':48+i*1.1,'bpm':142,'Dplus_m':65}
write_private(profile/'journal.bin',{'days':days,'runs':runs})
write_private(profile/'settings.bin',default_settings(True))
points = [[48.20+.015*math.sin(i/15),-3.20+.025*math.cos(i/15),60+20*math.sin(i/11),2.6+.6*math.sin(i/7),i*40] for i in range(97)]
metrics = [[i*40,140+18*math.sin(i/11),2.6+.6*math.sin(i/7),60] for i in range(97)]
write_private(profile/'routes'/'1000.bin',{'points':points,'metrics':metrics})
write_private(profile/'status.bin',{'time':today.isoformat()+'T08:30:00','message':'Garmin synchronisé','state':'ok'})
serve(app,host='127.0.0.1',port=int(os.environ.get('SPORTEL_PORT', 18743)),threads=3)
