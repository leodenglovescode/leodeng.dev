#!/usr/bin/env python3
"""Private Spotify PKCE authorization and refresh-token storage."""
import argparse
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

SCOPE = 'user-read-playback-state'
REDIRECT = 'http://127.0.0.1:8765/callback'


def valid_callback_host(value):
    # The listener is loopback-only. Accept local browser/tunnel aliases, while
    # rejecting arbitrary Host headers (including DNS-rebinding destinations).
    if not isinstance(value, str):
        return False
    try:
        parsed = urllib.parse.urlsplit('//'+value)
        return (parsed.hostname in ('127.0.0.1', 'localhost', '::1')
                and parsed.port in (None, 8765) and parsed.username is None
                and parsed.password is None and not parsed.path and not parsed.query
                and not parsed.fragment)
    except ValueError:
        return False


class SpotifyError(Exception):
    def __init__(self, status=0, retry_after=60):
        self.status, self.retry_after = status, retry_after
        super().__init__(f'Spotify request failed (HTTP {status})' if status else 'Spotify unavailable')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(url, token='', form=None):
    # Only Spotify endpoints receive account credentials. No arbitrary URLs.
    if url not in ('https://accounts.spotify.com/api/token', 'https://api.spotify.com/v1/me/player',
                   'https://api.spotify.com/v1/me/player/devices'):
        raise ValueError('Invalid Spotify endpoint')
    headers = {'Accept': 'application/json', 'User-Agent': 'leodeng-spotify-monitor/1'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=10) as response:
            if response.status == 204:
                return None
            data = response.read(1024*1024+1)
            if len(data) > 1024*1024:
                raise SpotifyError()
            value = json.loads(data)
            if not isinstance(value, dict):
                raise SpotifyError()
            return value
    except urllib.error.HTTPError as error:
        try:
            retry = max(1, int(error.headers.get('Retry-After', '60')))
        except (TypeError, ValueError):
            retry = 60
        error.close()
        raise SpotifyError(error.code, retry) from None
    except (OSError, ValueError):
        raise SpotifyError() from None


def save_private(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(prefix='.spotify-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as output:
            json.dump(value, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_private(path):
    path = Path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid() or info.st_size > 65536:
        raise ValueError('Spotify credentials must be a private owner-controlled file')
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError('Invalid Spotify credentials')
    return value


def token_values(response, previous):
    if not isinstance(response, dict):
        raise ValueError('Invalid Spotify token response')
    access, refresh = response.get('access_token'), response.get('refresh_token', previous.get('refresh_token'))
    scope = response.get('scope', previous.get('scope', ''))
    lifetime = response.get('expires_in')
    if (not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh
            or not isinstance(scope, str) or SCOPE not in scope.split() or type(lifetime) not in (int, float) or not 0 < lifetime <= 86400
            or response.get('token_type', '').lower() != 'bearer'):
        raise ValueError('Spotify did not grant the required read-only access')
    return {**previous, 'access_token': access, 'refresh_token': refresh, 'scope': scope,
            'expires_at': time.time()+lifetime}


class SpotifyClient:
    def __init__(self, path, request=request_json):
        self.path, self.request = Path(path), request
        self.value = load_private(self.path)

    def refresh(self):
        response = self.request('https://accounts.spotify.com/api/token', form={
            'grant_type': 'refresh_token', 'refresh_token': self.value['refresh_token'],
            'client_id': self.value['client_id']})
        updated = token_values(response, self.value)
        save_private(self.path, updated)
        self.value = updated

    def get(self, endpoint):
        if self.value.get('expires_at', 0) <= time.time()+60:
            self.refresh()
        try:
            return self.request('https://api.spotify.com/v1/'+endpoint, token=self.value['access_token'])
        except SpotifyError as error:
            if error.status != 401:
                raise
        self.refresh()
        return self.request('https://api.spotify.com/v1/'+endpoint, token=self.value['access_token'])


def authorization(client_id, path):
    if not isinstance(client_id, str) or not client_id.isalnum() or len(client_id) != 32:
        raise ValueError('Invalid Spotify Client ID')
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    link = 'https://accounts.spotify.com/authorize?'+urllib.parse.urlencode({
        'client_id': client_id, 'response_type': 'code', 'redirect_uri': REDIRECT,
        'scope': SCOPE, 'state': state, 'code_challenge_method': 'S256', 'code_challenge': challenge})
    complete = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Callback URLs contain authorization codes.

        def do_GET(self):
            nonlocal complete
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            hosts = self.headers.get_all('Host', [])
            if len(hosts) != 1 or not valid_callback_host(hosts[0]):
                self.respond(400, 'Open the login helper at http://127.0.0.1:8765/ through the SSH tunnel.')
                return
            if parsed.path == '/':
                self.send_response(302)
                # OAuth always uses the exact registered IPv4 redirect URI,
                # even when a browser initially opens localhost or IPv6.
                destination = link if hosts[0] == '127.0.0.1:8765' else 'http://127.0.0.1:8765/'
                self.send_header('Location', destination)
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
            if (parsed.path != '/callback' or len(query.get('state', [])) != 1
                    or not hmac.compare_digest(query['state'][0].encode(), state.encode())):
                self.respond(400, 'Invalid or expired Spotify login. Return to the login helper.')
                return
            if query.get('error') or len(query.get('code', [])) != 1:
                self.respond(400, 'Spotify authorization was declined.')
                return
            try:
                response = request_json('https://accounts.spotify.com/api/token', form={
                    'grant_type': 'authorization_code', 'code': query['code'][0], 'redirect_uri': REDIRECT,
                    'client_id': client_id, 'code_verifier': verifier})
                save_private(path, token_values(response, {'client_id': client_id}))
            except (SpotifyError, ValueError, OSError):
                self.respond(502, 'Spotify login could not be saved. Retry from the login helper.')
                return
            complete = True
            self.respond(200, 'Spotify connected. You can close this tab and the SSH tunnel.')

        def respond(self, status, text):
            data = text.encode()
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(data)

    deadline = time.monotonic()+1800
    with HTTPServer(('127.0.0.1', 8765), Handler) as server:
        server.timeout = 1
        print('Spotify login ready at http://127.0.0.1:8765/ (expires in 30 minutes)', flush=True)
        while not complete and time.monotonic() < deadline:
            server.handle_request()
    if not complete:
        raise ValueError('Spotify login expired')
    print('Spotify connected; credentials saved privately.', flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-id', required=True)
    parser.add_argument('--credentials', required=True, type=Path)
    args = parser.parse_args()
    try:
        authorization(args.client_id, args.credentials)
    except (ValueError, OSError, SpotifyError):
        raise SystemExit('Spotify authorization unavailable; check configuration and retry.') from None
