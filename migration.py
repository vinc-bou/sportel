"""Preserve all old records, including after an interrupted migration."""
import shutil
import sys
from pathlib import Path

from core import read_private, write_private

source, profile = (Path(arg) for arg in sys.argv[1:])
old = read_private(source/'journal.bin')
if not old or not isinstance(old.get('days'), dict) or not isinstance(old.get('runs'), dict):
    raise ValueError('Historique Coach42 invalide')
new = read_private(profile/'journal.bin')
if new:
    if old.get('profile') != new.get('profile'):
        raise ValueError('Les deux historiques appartiennent à des comptes différents')
    merged = dict(new)
    for kind in ('days','runs'):
        rows = dict(new[kind])
        for key, row in old[kind].items():
            rows[key] = {**rows.get(key,{}), **{k:v for k,v in row.items() if v is not None}}
        merged[kind] = rows
    write_private(profile/'journal.bin', merged)
else:
    shutil.copy2(source/'journal.bin', profile/'journal.bin')
old_token = source/'session.bin'
new_token = profile/'session.bin'
if old_token.exists() and (not new_token.exists() or old_token.stat().st_mtime >= new_token.stat().st_mtime):
    if not read_private(old_token):
        raise ValueError('Session Garmin illisible')
    shutil.copy2(old_token, new_token)
result = read_private(profile/'journal.bin')
assert all(old[k].keys() <= result[k].keys() for k in ('days','runs'))
if new:
    assert all(new[k].keys() <= result[k].keys() for k in ('days','runs'))
print('Historique SPORTEL :', len(result['days']), 'jours et', len(result['runs']), 'courses.')
