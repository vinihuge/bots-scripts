#!/usr/bin/env python3
"""Read-only status monitor for the transferred Cursor run (no secrets in output)."""
import base64
import json
import pathlib
import urllib.request

home = pathlib.Path.home() / '.hermes/profiles/zeus'
name = 'CURSOR_API_KEY_1'
lines = (home / '.env').read_text().splitlines()
key = next((line.split('=', 1)[1].strip() for line in lines if line.startswith(name + '=')), None)
if not key:
    raise SystemExit('Cursor key absent in Zeus profile')
agent_id = 'bc-445ab0ec-78bb-4146-abad-8ea346f64f68'
headers = {'Authorization': 'Basic ' + base64.b64encode((key + ':').encode()).decode()}
url = 'https://api.cursor.com/v1/agents/' + agent_id
with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
    agent = json.load(response)
run_id = agent.get('latestRunId')
run_status = None
if run_id:
    with urllib.request.urlopen(urllib.request.Request(url + '/runs/' + run_id, headers=headers), timeout=20) as response:
        run_status = json.load(response).get('status')
print(json.dumps({'agent_id': agent_id, 'agent_status': agent.get('status'), 'latest_run_id': run_id, 'run_status': run_status}, sort_keys=True))
