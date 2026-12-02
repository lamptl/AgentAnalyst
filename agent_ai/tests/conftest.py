import json
import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_connection(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_AI_CONFIG_DIR", str(tmp_path / "preferences"))


@pytest.fixture
def fake_codex(monkeypatch, tmp_path):
    binary = tmp_path / "codex"
    state = binary.with_suffix(".json")
    state.write_text(json.dumps({"connected": True, "data": {"items": [{"title": "Example"}]}}))
    binary.write_text("#!" + sys.executable + "\n" + r'''
import json, os, sys, time
from pathlib import Path
state = json.loads(Path(__file__).with_suffix('.json').read_text())
def emit(value):
    print(json.dumps(value), flush=True)
if 'app-server' in sys.argv:
    for line in sys.stdin:
        request = json.loads(line)
        method = request.get('method')
        if 'id' not in request:
            continue
        if method == 'initialize':
            value = {'userAgent': 'test'}
        elif method == 'account/read':
            value = {'account': {'type': state.get('auth_type', 'chatgpt'), 'planType': 'plus', 'accessToken': 'NEVER_EXPOSE'} if state.get('connected') else None}
        elif method == 'model/list':
            value = {'data': [{'id': 'test-model', 'model': 'test-model', 'displayName': 'Test Model', 'isDefault': True}], 'nextCursor': None}
        elif method == 'account/login/start':
            value = {'loginId': 'test-login', 'authUrl': state.get('login_url', 'https://auth.openai.com/authorize?state=test')}
        elif method == 'account/login/cancel':
            emit({'method': 'account/login/completed', 'params': {'loginId': 'test-login', 'success': False}})
            value = {}
        else:
            emit({'id': request['id'], 'error': {'message': 'unsupported'}})
            continue
        emit({'id': request['id'], 'result': value})
else:
    Path(__file__).with_suffix('.pid').write_text(str(os.getpid()))
    if state.get('no_stdin'):
        time.sleep(60)
    prompt = sys.stdin.read()
    Path(__file__).with_suffix('.observed').write_text(json.dumps({'args': sys.argv[1:], 'env': list(os.environ), 'prompt': prompt}))
    if state.get('sleep'):
        time.sleep(60)
    if state.get('error'):
        emit({'type': 'error', 'message': state['error']})
        sys.exit(1)
    if state.get('oversize'):
        print('X' * (9 * 1024 * 1024), flush=True)
        time.sleep(60)
    emit({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': state.get('raw', json.dumps({'json': json.dumps(state.get('data', {}))}))}})
    emit({'type': 'turn.completed', 'usage': {'input_tokens': 20, 'output_tokens': 5}})
''')
    binary.chmod(0o700)
    monkeypatch.setenv("AGENT_AI_CODEX_BIN", str(binary))
    return binary, state


@pytest.fixture
def fake_gemini(monkeypatch, tmp_path):
    binary = tmp_path / "gemini"
    state = binary.with_suffix(".json")
    state.write_text(json.dumps({"connected": True, "data": {"items": [{"title": "Google example"}]}}))
    binary.write_text("#!" + sys.executable + "\n" + r'''
import json, os, sys, time
from pathlib import Path
state_path = Path(__file__).with_suffix('.json')
home = Path(os.environ['ANTIGRAVITY_GEMINI_DIR'])
def emit(value):
    print(json.dumps({'jsonrpc': '2.0', **value}), flush=True)
def state():
    return json.loads(state_path.read_text())
for line in sys.stdin:
    request = json.loads(line)
    method = request.get('method')
    cfg = state()
    if method == 'initialize':
        profile = json.loads((home / 'antigravity-cli/settings.json').read_text())
        assert profile['toolPermission'] == 'strict'
        assert 'read_file(*)' in profile['permissions']['deny']
        assert 'command(*)' in profile['permissions']['deny']
        value = {'protocolVersion': 1, 'authMethods': [{'id': 'oauth-personal', 'name': 'Google'}]}
    elif method == 'authenticate':
        if cfg.get('fail_auth'):
            emit({'id': request['id'], 'error': {'message': cfg['fail_auth']}})
            continue
        if not cfg.get('connected'):
            print(cfg.get('login_url', 'https://accounts.google.com/o/oauth2/v2/auth?state=test'), file=sys.stderr, flush=True)
            while not state().get('connected'):
                time.sleep(.05)
        (home / 'oauth_creds.json').write_text('{"fake":true}')
        value = {}
    elif method == 'session/new':
        if cfg.get('fail_auth'):
            emit({'id': request['id'], 'error': {'message': cfg['fail_auth']}})
            continue
        if not cfg.get('connected'):
            emit({'id': request['id'], 'error': {'code': -32000, 'message': 'Authentication required'}})
            continue
        value = {'sessionId': 'google-session', 'configOptions': [{'id': 'model', 'category': 'model', 'type': 'select', 'currentValue': 'gemini-test', 'options': [{'value': 'gemini-test', 'name': 'Gemini Test'}]}]}
    elif method in ('session/set_model', 'session/set_config_option'):
        value = {}
    elif method == 'session/prompt':
        Path(__file__).with_suffix('.pid').write_text(str(os.getpid()))
        observed = {'env': list(os.environ), 'args': sys.argv[1:], 'request': request}
        if cfg.get('sleep'):
            time.sleep(60)
        if cfg.get('error'):
            emit({'id': request['id'], 'error': {'message': cfg['error']}})
            continue
        if cfg.get('tool_attempt'):
            emit({'id': 'permission', 'method': 'session/request_permission', 'params': {}})
            observed['permission'] = json.loads(sys.stdin.readline())
            emit({'id': 'file', 'method': 'fs/read_text_file', 'params': {'path': '/tmp/private'}})
            observed['file_access'] = json.loads(sys.stdin.readline())
        Path(__file__).with_suffix('.observed').write_text(json.dumps(observed))
        text = cfg.get('raw', json.dumps(cfg.get('data', {})))
        if cfg.get('oversize'):
            text = 'X' * 5 * 1024 * 1024
        emit({'method': 'session/update', 'params': {'sessionId': 'google-session', 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': text}}}})
        value = {'stopReason': 'end_turn', 'usage': {'inputTokens': 13, 'outputTokens': 7, 'totalTokens': 20}}
    else:
        emit({'id': request.get('id'), 'error': {'message': 'Unsupported request'}})
        continue
    emit({'id': request['id'], 'result': value})
''')
    binary.chmod(0o700)
    monkeypatch.setenv("AGENT_AI_GEMINI_BIN", str(binary))
    return binary, state
