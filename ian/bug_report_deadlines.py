#!/usr/bin/env python3
"""Varre confirmações pendentes do #bug-report; idempotente por fio e URL."""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

HOME = Path(os.environ.get('HERMES_HOME', str(Path.home() / '.hermes/profiles/ian')))
STATE = HOME / 'state/bug-report-pendencias.json'
BRT = ZoneInfo('America/Sao_Paulo')
REPO = 'WetrackWise/wetrackwise'


def token():
    for line in (HOME / '.env').read_text().splitlines():
        if line.startswith('SLACK_BOT_TOKEN='):
            return line.split('=', 1)[1].strip().strip('"\'')
    raise RuntimeError('SLACK_BOT_TOKEN ausente')


def slack(method, params, post=False):
    data = urllib.parse.urlencode(params).encode() if post else None
    url = 'https://slack.com/api/' + method
    if not post:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=data, headers={'Authorization': 'Bearer ' + token()})
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.load(response)
    if not result.get('ok'):
        raise RuntimeError(f'Slack {method}: {result.get("error")}')
    return result


def gh(*args):
    return subprocess.check_output(['gh', *args], text=True, timeout=40).strip()


def save(data, path):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, path)


def thread_messages(entry):
    messages = []
    cursor = None
    while True:
        params = {'channel': entry['channel'], 'ts': entry['thread_ts'], 'limit': 100}
        if cursor:
            params['cursor'] = cursor
        result = slack('conversations.replies', params)
        messages.extend(result.get('messages', []))
        cursor = result.get('response_metadata', {}).get('next_cursor')
        if not cursor:
            return messages


def find_issue(entry):
    if entry.get('issue'):
        issue = json.loads(gh('issue', 'view', str(entry['issue']), '-R', REPO, '--json', 'number,body,url,state,labels'))
        if entry['source_url'] not in issue['body']:
            raise RuntimeError('issue registrada não contém o link do relato; revisão manual')
        return issue
    # Índice de busca pode atrasar: varrer issues recém-criadas via REST, inclusive fechadas.
    page = 1
    while page <= 5:
        items = json.loads(gh('api', f'repos/{REPO}/issues?state=all&sort=created&direction=desc&per_page=100&page={page}'))
        for item in items:
            if 'pull_request' not in item and entry['source_url'] in (item.get('body') or ''):
                return {'number': item['number'], 'body': item['body'], 'url': item['html_url'], 'state': item['state'].upper(), 'labels': item['labels']}
        if len(items) < 100:
            break
        page += 1
    return None


def process(entry, now, dry_run):
    if entry.get('status') == 'concluida':
        return 'skip concluida'
    deadline = dt.datetime.fromisoformat(entry['deadline_brt']).astimezone(BRT)
    if now < deadline:
        return 'aguardando prazo ' + deadline.isoformat()
    messages = thread_messages(entry) if not dry_run else []
    # Resposta humana depois da pergunta invalida o vencimento automático; conteúdo exige PO.
    if any(m.get('user') == entry['user'] and float(m['ts']) > float(entry['confirmation_ts']) for m in messages):
        entry['status'] = 'revisar-resposta'
        return 'resposta recebida; revisão humana necessária'
    issue = find_issue(entry) if not dry_run else ({'number': entry['issue'], 'url': f'https://github.com/{REPO}/issues/{entry["issue"]}', 'labels': []} if entry.get('issue') else None)
    if issue is None:
        if not entry.get('body_file') or not Path(entry['body_file']).exists():
            raise RuntimeError('corpo literal/prints ausentes: não abrir issue incompleta')
        if dry_run:
            return 'SIMULADO abrir uma issue com origem-slack e interpretacao-nao-confirmada'
        warning = (f'⚠️ Interpretação não confirmada por <@{entry["user"]}> até '
                   f'{deadline.strftime("%d/%m/%Y %H:%M BRT")}; o texto literal abaixo é a fonte.')
        body = Path(entry['body_file']).read_text()
        if entry['source_url'] not in body or '## Relato original' not in body or '## Print' not in body:
            raise RuntimeError('rascunho não contém relato literal, link e print')
        body = warning + '\n\n' + body.replace('## Dúvidas abertas', '## Dúvidas abertas\n' + warning + '\n', 1)
        body_path = STATE.parent / ('issue-vencida-' + entry['thread_ts'] + '.md')
        body_path.write_text(body)
        url = gh('issue', 'create', '-R', REPO, '--title', entry['title'], '--body-file', str(body_path), '--label', 'origem-slack', '--label', 'interpretacao-nao-confirmada')
        entry['issue'] = int(url.rstrip('/').split('/')[-1])
        issue = find_issue(entry)
        if issue is None:
            raise RuntimeError('criação não verificada no GitHub')
    else:
        entry['issue'] = issue['number']
    labels = [l['name'] if isinstance(l, dict) else l for l in issue['labels']]
    if 'interpretacao-nao-confirmada' not in labels and not dry_run:
        warning = (f'⚠️ Interpretação não confirmada por <@{entry["user"]}> até '
                   f'{deadline.strftime("%d/%m/%Y %H:%M BRT")}; o texto literal abaixo é a fonte.')
        body = issue['body'] or ''
        if warning not in body:
            body = warning + '\n\n' + body
            if '## Dúvidas abertas' in body:
                body = body.replace('## Dúvidas abertas', '## Dúvidas abertas\n' + warning + '\n', 1)
            body_path = STATE.parent / ('issue-vencida-' + str(entry['issue']) + '.md')
            body_path.write_text(body)
            gh('issue', 'edit', str(entry['issue']), '-R', REPO, '--body-file', str(body_path))
        gh('issue', 'edit', str(entry['issue']), '-R', REPO, '--add-label', 'interpretacao-nao-confirmada')
    if dry_run:
        return f'SIMULADO issue existente #{entry["issue"]}; não abrir duplicata; adicionar label e avisar no fio'
    checked = find_issue(entry)
    if 'interpretacao-nao-confirmada' not in [x['name'] if isinstance(x, dict) else x for x in checked['labels']]:
        raise RuntimeError('label não persistiu')
    url = checked['url']
    if not any(url in m.get('text', '') and 'sem a tua confirmação' in m.get('text', '') for m in messages):
        text = f'<@{entry["user"]}> abri a #{entry["issue"]} com o entendimento acima, ainda sem a tua confirmação: {url}. Se algo estiver errado, me diz aqui que eu ajusto.\n_Skills:_ ian-po, frota-comunicacao'
        posted = slack('chat.postMessage', {'channel': entry['channel'], 'thread_ts': entry['thread_ts'], 'text': text}, post=True)
        if not any(m.get('ts') == posted['ts'] and url in m.get('text', '') for m in thread_messages(entry)):
            raise RuntimeError('resposta não verificada no Slack')
    entry['status'] = 'aberta-sem-confirmacao'
    return f'#{entry["issue"]} rotulada, resposta verificada'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--state', type=Path, default=STATE)
    p.add_argument('--now', help='ISO com fuso; para simulação')
    p.add_argument('--dry-run', action='store_true')
    a = p.parse_args()
    now = dt.datetime.fromisoformat(a.now).astimezone(BRT) if a.now else dt.datetime.now(BRT)
    a.state.parent.mkdir(parents=True, exist_ok=True)
    with (a.state.with_suffix('.lock')).open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(a.state.read_text())
        failures = 0
        for entry in data['pendencias']:
            try:
                result = process(entry, now, a.dry_run)
                print(entry['thread_ts'], result)
                if not a.dry_run:
                    save(data, a.state)
            except Exception as exc:
                failures += 1
                print(entry['thread_ts'], 'ERRO:', exc, file=sys.stderr)
        return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
