"""Codex Account Helper. Python 3.10+, standard library only; loopback only."""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import hmac
import http.server
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

APP_DIR = Path(__file__).resolve().parent
HOST = '127.0.0.1'
DEFAULT_PORT = 18766
PROXY = 'http://127.0.0.1:65532'
DEFAULT_URL = 'https://chatgpt.com/'
LOGIN_HOSTS = frozenset({'auth.openai.com', 'auth0.openai.com', 'chatgpt.com',
                         'chat.openai.com', 'login.openai.com', 'platform.openai.com'})
STATUSES = ('正常', '待授权', '已失效')
MAX_BODY = 2 * 1024 * 1024


class UserError(Exception):
    pass


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + secrets.token_hex(5) + '.tmp')
    try:
        with temp.open('x', encoding='utf-8', newline='\n') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError, OSError) as e:
        raise UserError(f'{path.name} 无法读取；原文件已保留，请检查或从备份恢复。') from e


def normalize_secret(raw: str) -> str:
    value = re.sub(r'\s+', '', raw).upper().rstrip('=')
    if not re.fullmatch(r'[A-Z2-7]+', value):
        raise UserError('2FA 密钥不是有效的 Base32（只能包含 A-Z、2-7）。')
    try:
        decoded = base64.b32decode(value + '=' * (-len(value) % 8))
        if len(decoded) < 10 or base64.b32encode(decoded).decode().rstrip('=') != value:
            raise ValueError()
    except (ValueError, base64.binascii.Error) as e:
        raise UserError('2FA 密钥长度或 Base32 编码有误。') from e
    return value


def parse_totp(raw: str) -> dict:
    raw = raw.strip()
    algorithm, digits, period = 'SHA1', 6, 30
    if raw.lower().startswith('otpauth://'):
        uri = urllib.parse.urlsplit(raw)
        if uri.scheme.lower() != 'otpauth' or uri.netloc.lower() != 'totp':
            raise UserError('仅支持 otpauth://totp/，不支持 HOTP。')
        query = urllib.parse.parse_qs(uri.query, keep_blank_values=True)
        for key in ('secret', 'algorithm', 'digits', 'period'):
            if key in query and len(query[key]) != 1:
                raise UserError('otpauth 链接中存在重复参数。')
        raw = query.get('secret', [''])[0]
        algorithm = query.get('algorithm', ['SHA1'])[0].upper()
        try:
            digits = int(query.get('digits', ['6'])[0])
            period = int(query.get('period', ['30'])[0])
        except ValueError as e:
            raise UserError('otpauth 的 digits/period 参数无效。') from e
    if algorithm not in ('SHA1', 'SHA256', 'SHA512'):
        raise UserError('仅支持 SHA1、SHA256、SHA512。')
    if digits != 6:
        raise UserError('此工具用于 6 位验证码；该链接指定了其他位数，请核对。')
    if not 1 <= period <= 300:
        raise UserError('TOTP 周期必须在 1～300 秒之间。')
    return {'secret': normalize_secret(raw), 'algorithm': algorithm, 'digits': digits, 'period': period}


def totp_code(secret: str, timestamp: float | None = None, digits: int = 6,
              period: int = 30, algorithm: str = 'SHA1') -> str:
    timestamp = time.time() if timestamp is None else timestamp
    key = base64.b32decode(secret + '=' * (-len(secret) % 8), casefold=True)
    counter = struct.pack('>Q', int(timestamp // period))
    digest = hmac.new(key, counter, getattr(hashlib, algorithm.lower())).digest()
    offset = digest[-1] & 15
    value = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7fffffff
    return str(value % (10 ** digits)).zfill(digits)


def code_info(account: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    config = account['totp']
    period = config['period']
    expires = (int(now // period) + 1) * period
    return {'code': totp_code(timestamp=now, **config), 'expires_at': expires,
            'remaining': max(0, math.ceil(expires - now)), 'period': period, 'server_time': now}


def split_account_line(line: str) -> list[str]:
    line = line.strip()
    match = re.search(r'-{4,}|[|,，\t]| +', line)
    delimiter = match.group() if match else ' '
    if match and delimiter.isspace() and '\t' not in delimiter:
        following = re.match(r'-{4,}|[|,，\t]', line[match.end():])
        if following:
            delimiter = following.group()
    if delimiter.startswith('----'):
        parts = re.split(r'-{4,}', line, maxsplit=2)
    elif delimiter in ('\t', '|', ',', '，'):
        parts = next(csv.reader([line], delimiter=delimiter, skipinitialspace=True, strict=True))
    else:
        parts = re.split(r'\s+', line.strip(), maxsplit=2)
    return [x.strip() for x in parts]


def parse_accounts(text: str) -> tuple[list[dict], list[dict]]:
    records, errors = [], []
    lines = text.lstrip('\ufeff').splitlines()
    if len(lines) > 2000:
        raise UserError('单次最多导入 2000 行。')
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        try:
            parts = split_account_line(line)
            if parts and parts[0].casefold() in ('邮箱', 'email', 'e-mail'):
                continue
            if len(parts) != 3:
                raise UserError('需要恰好 3 列：邮箱、密码、2FA 密钥。分隔符出现在密码内时请用 CSV 双引号。')
            email, password, secret = parts
            if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or len(email) > 320:
                raise UserError('邮箱格式无效。')
            if not password or len(password) > 4096:
                raise UserError('密码为空或过长。')
            records.append({'email': email, 'password': password, 'totp': parse_totp(secret)})
        except (UserError, csv.Error, ValueError) as e:
            errors.append({'line': number, 'message': str(e) if isinstance(e, UserError) else '该行分隔或链接格式有误。'})
    return records, errors


def validate_url(raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return DEFAULT_URL
    if len(raw) > 16384 or any(ord(c) < 33 for c in raw) or '\\' in raw:
        raise UserError('授权链接包含空白、控制字符或长度异常。')
    try:
        url = urllib.parse.urlsplit(raw)
        valid = (url.scheme == 'https' and url.hostname in LOGIN_HOSTS
                 and url.port in (None, 443) and not url.username and not url.password)
    except ValueError:
        valid = False
    if not valid:
        raise UserError('请粘贴 OpenAI/ChatGPT 官方 HTTPS 登录或 OAuth 授权链接。')
    return raw  # Preserve OAuth state, PKCE and redirect_uri byte-for-byte.


def discover_browsers() -> dict:
    found = {}
    candidates = {
        'edge': [Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe',
                 Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Microsoft/Edge/Application/msedge.exe'],
        'chrome': [Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Google/Chrome/Application/chrome.exe',
                   Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Google/Chrome/Application/chrome.exe',
                   Path(os.environ.get('LOCALAPPDATA', '')) / 'Google/Chrome/Application/chrome.exe']}
    if os.name == 'nt':
        import winreg
        for name, exe in [('edge', 'msedge.exe'), ('chrome', 'chrome.exe')]:
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, 'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\' + exe) as key:
                        candidates[name].insert(0, Path(winreg.QueryValue(key, '').strip('"')))
                except OSError:
                    pass
    for name, paths in candidates.items():
        for path in paths:
            if path.is_file():
                found[name] = str(path.resolve())
                break
    return found


def proxy_ready() -> bool:
    try:
        with socket.create_connection(('127.0.0.1', 65532), timeout=0.35):
            return True
    except OSError:
        return False


class Store:
    def __init__(self, root: Path, source: Path = APP_DIR):
        self.root, self.source = root.resolve(), source.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.path = self.root / 'accounts.json'
        self.settings = read_json(self.root / 'settings.json', {'port': DEFAULT_PORT, 'browser': 'edge'})
        self.port = int(self.settings.get('port', DEFAULT_PORT))
        if not 1024 <= self.port <= 65535:
            raise UserError('settings.json 中的端口应在 1024～65535。')
        if not (self.root / 'settings.json').exists():
            atomic_json(self.root / 'settings.json', self.settings)
        state_path = self.root / '.local-state.json'
        self.state = read_json(state_path, None)
        if self.state is None:
            self.state = {'admin_token': secrets.token_urlsafe(32), 'binding_key': secrets.token_hex(32)}
            atomic_json(state_path, self.state)
        if not self.path.exists():
            atomic_json(self.path, {'version': 1, 'next_sequence': 1, 'accounts': []})
        self.read()  # Fail safely on a damaged file, never replace it with an empty store.

    @property
    def origin(self):
        return f'http://{HOST}:{self.port}'

    def read(self):
        doc = read_json(self.path, None)
        if not isinstance(doc, dict) or doc.get('version') != 1 or not isinstance(doc.get('accounts'), list):
            raise UserError('accounts.json 格式不正确，文件已保留。')
        return doc

    def write(self, doc):
        atomic_json(self.path, doc)

    def get_account(self, account_id):
        with self.lock:
            for account in self.read()['accounts']:
                if account['id'] == account_id:
                    return account
        raise UserError('找不到此账号。')

    def token_for(self, account_id):
        return hmac.new(bytes.fromhex(self.state['binding_key']), account_id.encode(), hashlib.sha256).hexdigest()

    def extension_account(self, token):
        with self.lock:
            for account in self.read()['accounts']:
                if hmac.compare_digest(self.token_for(account['id']), token):
                    return account
        return None

    def import_text(self, text):
        records, errors = parse_accounts(text)
        if errors:
            return {'imported': 0, 'duplicates': 0, 'errors': errors}
        if not records:
            raise UserError('没有可导入的账号行。')
        with self.lock:
            doc = self.read()
            known = {a['email'].casefold() for a in doc['accounts']}
            imported, duplicates = 0, 0
            for record in records:
                if record['email'].casefold() in known:
                    duplicates += 1
                    continue
                number = doc['next_sequence']
                doc['next_sequence'] += 1
                now = int(time.time())
                record.update(id=uuid.uuid4().hex, number=number, label=f'Codex-{number:02d}',
                              note='', status='待授权', created_at=now, updated_at=now)
                doc['accounts'].append(record)
                known.add(record['email'].casefold())
                imported += 1
            if imported:
                self.write(doc)
        return {'imported': imported, 'duplicates': duplicates, 'errors': []}

    def update(self, account_id, note, status):
        if not isinstance(note, str) or len(note) > 1000 or status not in STATUSES:
            raise UserError('备注最长 1000 字，状态必须为正常、待授权或已失效。')
        with self.lock:
            doc = self.read()
            for account in doc['accounts']:
                if account['id'] == account_id:
                    account.update(note=note, status=status, updated_at=int(time.time()))
                    self.write(doc)
                    return {'ok': True}
        raise UserError('找不到此账号。')

    def summary(self):
        with self.lock:
            return [{key: account[key] for key in ('id', 'label', 'email', 'note', 'status')}
                    for account in self.read()['accounts']]

    def remove(self, account_id):
        with self.lock:
            doc = self.read()
            for index, account in enumerate(doc['accounts']):
                if account['id'] == account_id:
                    # Keep a local recovery record before committing the removal.
                    # Extension access is revoked because only active accounts
                    # are accepted by extension_account(). Never reuse a number.
                    backup = self.root / 'backups' / ('removed-' + time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(4) + '.json')
                    atomic_json(backup, {'version': 1, 'removed_at': int(time.time()), 'account': account})
                    del doc['accounts'][index]
                    self.write(doc)
                    return {'ok': True, 'backup_created': True, 'profile_preserved': True}
        raise UserError('找不到此账号，可能已移除。')

    def prepare_extension(self, account):
        folder = self.root / 'bound-extensions' / account['label']
        folder.mkdir(parents=True, exist_ok=True)
        template = self.source / 'extension'
        for filename in ('background.js', 'content.js'):
            source, target = template / filename, folder / filename
            if not target.exists() or target.read_bytes() != source.read_bytes():
                shutil.copyfile(source, target)
        manifest = read_json(template / 'manifest.json', {})
        manifest['name'] = f"Codex Helper · {account['label']}"
        atomic_json(folder / 'manifest.json', manifest)
        config = {'origin': self.origin, 'token': self.token_for(account['id']), 'label': account['label']}
        (folder / 'config.js').write_text('const BINDING = Object.freeze(' + json.dumps(config) + ');\n', encoding='utf-8')
        return folder

    def browser_command(self, account, url, extensions_page=False):
        browsers = discover_browsers()
        name = self.settings.get('browser', 'edge')
        if name not in browsers:
            name = next(iter(browsers), None)
        if name is None:
            raise UserError('未找到 Edge/Chrome。请先安装其中一个浏览器。')
        profile = self.root / 'profiles' / account['label']
        profile.mkdir(parents=True, exist_ok=True)
        ext = self.prepare_extension(account)
        target = ('edge://extensions/' if name == 'edge' else 'chrome://extensions/') if extensions_page else validate_url(url)
        command = [browsers[name], '--user-data-dir=' + str(profile), '--load-extension=' + str(ext),
                   '--proxy-server=' + PROXY, '--proxy-bypass-list=localhost;127.0.0.1;[::1]',
                   '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                   '--disable-quic', '--new-window', target]
        return command, name, ext, profile

    def launch_browser(self, account_id, url='', extensions_page=False):
        if not extensions_page and not proxy_ready():
            raise UserError('Nano 代理 127.0.0.1:65532 未监听，请先启动 Nano。')
        account = self.get_account(account_id)
        command, browser, ext, profile = self.browser_command(account, url, extensions_page)
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {'ok': True, 'browser': browser, 'extension_path': str(ext), 'profile_path': str(profile)}

    def status(self):
        return {'proxy_ready': proxy_ready(), 'proxy': PROXY, 'browsers': list(discover_browsers()),
                'browser': self.settings.get('browser', 'edge'), 'root': str(self.root),
                'capabilities': read_json(self.source / 'browser-capabilities.json', {})}


class LocalServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'LocalAccountHelper/1.0'
    sys_version = ''

    @property
    def store(self) -> Store:
        return self.server.store

    def log_message(self, *args):
        pass  # Never log request bodies, query parameters, credentials, tokens or OAuth links.

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def safe_host(self):
        return self.headers.get('Host') == f'{HOST}:{self.store.port}'

    def origin_allowed(self, extension=False):
        origin = self.headers.get('Origin')
        if not origin:
            return True
        return origin == self.store.origin or (extension and bool(re.fullmatch(r'chrome-extension://[a-p]{32}', origin)))

    def token(self):
        value = self.headers.get('Authorization', '')
        return value[7:] if value.startswith('Bearer ') else ''

    def admin_allowed(self):
        return self.origin_allowed() and hmac.compare_digest(self.token(), self.store.state['admin_token'])

    def reply(self, status, payload, content_type='application/json; charset=utf-8', cors=False):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        elif isinstance(payload, str):
            payload = payload.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if cors and self.headers.get('Origin') and self.origin_allowed(extension=True):
            self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self):
        if self.safe_host() and self.path.startswith('/ext/') and self.origin_allowed(extension=True):
            self.reply(200, {}, cors=True)
        else:
            self.reply(403, {'error': '来源不允许。'})

    def do_GET(self):
        try:
            self.get()
        except UserError as e:
            self.reply(400, {'error': str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.reply(500, {'error': '本地服务读取失败，未返回账号数据。'})

    def get(self):
        if not self.safe_host():
            return self.reply(403, {'error': '只接受 127.0.0.1 的本机请求。'})
        path = urllib.parse.urlsplit(self.path).path
        if path == '/health':
            return self.reply(200, {'app': 'CodexAccountHelper', 'version': 1})
        assets = {'/': ('index.html', 'text/html; charset=utf-8'),
                  '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                  '/style.css': ('style.css', 'text/css; charset=utf-8')}
        if path in assets:
            name, mime = assets[path]
            return self.reply(200, (self.store.source / 'web' / name).read_bytes(), mime)
        if path.startswith('/ext/'):
            if not self.origin_allowed(extension=True):
                return self.reply(403, {'error': '来源不允许。'})
            account = self.store.extension_account(self.token())
            if account is None:
                return self.reply(401, {'error': '插件未绑定或绑定已失效，请从管理页重新打开专属窗口。'}, cors=True)
            if path == '/ext/status':
                return self.reply(200, {'label': account['label'], **code_info(account)}, cors=True)
            if path in ('/ext/email', '/ext/password'):
                field = path.rsplit('/', 1)[1]
                return self.reply(200, {'value': account[field]}, cors=True)
            if path == '/ext/code':
                return self.reply(200, code_info(account), cors=True)
            return self.reply(404, {'error': '无此接口。'}, cors=True)
        if path.startswith('/api/'):
            if not self.admin_allowed():
                return self.reply(401, {'error': '请双击“一键启动.bat”重新打开管理页。'})
            if path == '/api/accounts':
                return self.reply(200, {'accounts': self.store.summary()})
            if path == '/api/status':
                return self.reply(200, self.store.status())
            if path == '/api/codes':
                with self.store.lock:
                    accounts = self.store.read()['accounts']
                    now = time.time()
                    return self.reply(200, {'codes': {a['id']: code_info(a, now) for a in accounts}})
            return self.reply(404, {'error': '无此接口。'})
        return self.reply(404, {'error': '无此资源。'})

    def body(self):
        if self.headers.get_content_type() != 'application/json':
            raise UserError('只接受 JSON 请求。')
        if self.headers.get('Transfer-Encoding'):
            raise UserError('不接受分块请求。')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY:
                raise ValueError()
            body = json.loads(self.rfile.read(length).decode('utf-8'))
            if not isinstance(body, dict):
                raise ValueError()
            return body
        except (ValueError, UnicodeError) as e:
            raise UserError('请求格式无效或超过 2 MB。') from e

    def do_POST(self):
        try:
            if not self.safe_host() or not self.admin_allowed():
                return self.reply(403, {'error': '没有本机管理权限，请重新双击启动。'})
            body = self.body()
            path = urllib.parse.urlsplit(self.path).path
            if path == '/api/import':
                if not isinstance(body.get('text'), str):
                    raise UserError('请粘贴账号文本。')
                return self.reply(200, self.store.import_text(body['text']))
            if path == '/api/update':
                return self.reply(200, self.store.update(body.get('id'), body.get('note'), body.get('status')))
            if path == '/api/remove':
                return self.reply(200, self.store.remove(body.get('id')))
            if path == '/api/code':
                return self.reply(200, code_info(self.store.get_account(body.get('id'))))
            if path == '/api/open':
                # A normal account window always opens ChatGPT, even if an old
                # browser tab still sends a previously entered OAuth URL.
                return self.reply(200, self.store.launch_browser(body.get('id'), DEFAULT_URL))
            if path == '/api/authorize':
                url = body.get('url')
                if not isinstance(url, str) or not url.strip():
                    raise UserError('请先粘贴 Cockpit 为本次授权生成的完整链接。')
                return self.reply(200, self.store.launch_browser(body.get('id'), url))
            if path == '/api/extensions':
                return self.reply(200, self.store.launch_browser(body.get('id'), extensions_page=True))
            if path == '/api/extension-path':
                account = self.store.get_account(body.get('id'))
                return self.reply(200, {'value': str(self.store.prepare_extension(account))})
            if path == '/api/copy':
                account = self.store.get_account(body.get('id'))
                field = body.get('field')
                if field == 'code':
                    return self.reply(200, {'value': code_info(account)['code']})
                if field in ('email', 'password'):
                    return self.reply(200, {'value': account[field]})
                raise UserError('不支持复制此字段。')
            if path == '/api/shutdown':
                self.reply(200, {'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            return self.reply(404, {'error': '无此接口。'})
        except UserError as e:
            self.reply(400, {'error': str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.reply(500, {'error': '本地操作失败；请检查文件权限和可用磁盘空间。'})


def serve(store):
    try:
        server = LocalServer((HOST, store.port), Handler)
    except OSError as e:
        raise UserError(f'本地端口 {store.port} 无法监听；请检查是否被占用。') from e
    server.store = store
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()


class NoLocalRedirects(urllib.request.HTTPRedirectHandler):
    """Keep the local management token on the original loopback endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def local_request(store, path, *, method='GET', payload=None):
    req = urllib.request.Request(store.origin + path, method=method,
                                 headers={'Authorization': 'Bearer ' + store.state['admin_token'],
                                          'Content-Type': 'application/json'},
                                 data=json.dumps(payload).encode() if payload is not None else None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoLocalRedirects())
    with opener.open(req, timeout=1) as response:
        return json.load(response)


def ensure_service(store):
    """Start the loopback backend if needed without opening a browser window."""
    try:
        local_request(store, '/api/accounts')
    except Exception:
        logs = store.root / 'logs'
        logs.mkdir(exist_ok=True)
        with (logs / 'startup.log').open('a', encoding='utf-8') as log:
            proc = subprocess.Popen([sys.executable, str(APP_DIR / 'helper.py'), '--serve', '--data-dir', str(store.root)],
                                    cwd=APP_DIR, stdout=log, stderr=log,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for _ in range(60):
            time.sleep(0.15)
            try:
                local_request(store, '/api/accounts')
                break
            except Exception:
                if proc.poll() is not None:
                    raise UserError('服务启动失败，请查看 logs/startup.log；若端口被其他程序占用，请修改 settings.json。')
        else:
            raise UserError('本地服务启动超时，请检查 logs/startup.log。')


def launch(store):
    ensure_service(store)
    url = store.origin + '/#key=' + store.state['admin_token']
    if os.name == 'nt':
        os.startfile(url)
    else:
        import webbrowser
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--launch', action='store_true')
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--ensure', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=APP_DIR)
    args = parser.parse_args()
    try:
        store = Store(args.data_dir)
        if args.serve:
            serve(store)
        elif args.ensure:
            ensure_service(store)
        elif args.stop:
            try:
                local_request(store, '/api/shutdown', method='POST', payload={})
            except urllib.error.URLError:
                pass
        else:
            launch(store)
        return 0
    except UserError as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
