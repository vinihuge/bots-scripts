#!/usr/bin/env python3
"""Read-only Slack bot OK queue for the Zeus cron; never posts or approves."""
import json, os, re, time, urllib.parse, urllib.request
from pathlib import Path

ENV = Path.home()/'.hermes/profiles/zeus/.env'
token = next((line.partition('=')[2].strip().strip('"\'') for line in ENV.read_text().splitlines() if line.startswith('SLACK_BOT_TOKEN=')), None)
if not token:
    raise SystemExit('SLACK_BOT_TOKEN ausente')

def api(method, **kwargs):
    url = 'https://slack.com/api/' + method + '?' + urllib.parse.urlencode(kwargs)
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token})
    with urllib.request.urlopen(request, timeout=15) as r:
        payload = json.load(r)
    if not payload.get('ok'):
        raise RuntimeError(method + ': ' + str(payload.get('error')))
    return payload

channels = []
cursor = ''
while True:
    data = api('users.conversations', types='public_channel,private_channel', limit=200, cursor=cursor)
    channels += data['channels']  # users.conversations already returns memberships; is_member is often omitted.
    cursor = data.get('response_metadata', {}).get('next_cursor', '')
    if not cursor: break

request = re.compile(r'(?i)(?:\b(?:precis[oa]|aguardando|esperando|ped[io]|bloquead[oa]|travado)\b.{0,100}\b(?:ok|autoriz|aprova|libera|desbloque)|\b(?:ok|autoriz|aprova|libera|desbloque)\b.{0,100}\b(?:deploy|merge|valida|rotina)|\b(?:pode|posso)\b.{0,80}\b(?:deploy|merge|valida))')
now = time.time()
# Traverse recent parent threads, including old parents with recent replies.
queue = []
for channel in channels:
    cid = channel['id']
    # Stef/PoC encerrado; #iris nunca entra na fila (vigia não é menção).
    if cid in ('C0C997NJW2J', 'C0CNM2RLQCC'):
        continue
    cursor = ''
    parents = []
    for page in range(3):
        data = api('conversations.history', channel=cid, limit=200, cursor=cursor)
        parents += data.get('messages', [])
        cursor = data.get('response_metadata', {}).get('next_cursor', '')
        if not cursor: break
    for parent in parents:
        last = float(parent.get('latest_reply') or parent.get('ts') or 0)
        if last < now - 3600: continue
        if parent.get('reply_count'):
            messages = []
            reply_cursor = ''
            for _ in range(10):
                replies = api('conversations.replies', channel=cid, ts=parent['ts'], limit=200, cursor=reply_cursor)
                messages += replies.get('messages', [])
                reply_cursor = replies.get('response_metadata', {}).get('next_cursor', '')
                if not reply_cursor: break
            if reply_cursor:
                raise RuntimeError('thread beyond 2000 messages: ' + channel['name'])
        else:
            messages = [parent]
        # Sem menção ao Zeus no fio, o monitor não é pedido. Reply do Zeus depois fecha.
        if not any('<@U0C94S2Q6TE>' in (x.get('text') or '') for x in messages):
            continue
        for index, m in enumerate(messages):
            if now - float(m['ts']) > 1800: continue
            if m.get('user') in ('U0C94S2Q6TE', 'U0ABDHX9FAQ'): continue
            text = m.get('text', '')
            if re.search(r'(?i)n[aã]o.{0,40}\bok\b', text): continue
            if not request.search(text): continue
            if any(x.get('user') == 'U0C94S2Q6TE' and float(x['ts']) > float(m['ts']) for x in messages[index+1:]): continue
            queue.append({'channel':channel['name'],'channel_id':cid,'thread_ts':parent['ts'], 'ts':m['ts'],'user':m.get('user'),'text':text[:750]})
if queue:
    print(json.dumps({'watch_bucket':int(now//600),'pending':queue},ensure_ascii=False,sort_keys=True))
else:
    print('SEM PENDENCIAS')
