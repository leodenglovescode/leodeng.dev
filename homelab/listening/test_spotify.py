import copy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import spotify_auth as auth
import spotify_monitor as monitor
from test_music_assistant_monitor import FakeHTTP


def current():
    return {'is_playing': True, 'currently_playing_type': 'track', 'progress_ms': 12000,
            'device': {'id': 'private-device-id', 'name': 'Private-Family-Hostname', 'type': 'Speaker'},
            'item': {'id': 'a'*22, 'type': 'track', 'name': 'Song', 'duration_ms': 180000,
                     'artists': [{'name': 'Artist'}], 'album': {'name': 'Album', 'images': [
                         {'url': 'https://i.scdn.co/image/test'}]}}}


class PlaybackTests(unittest.TestCase):
    def test_device_identity_is_stable_and_names_are_private(self):
        track = monitor.playback(current(), {})[0]
        self.assertTrue(track['deviceId'].startswith('spotify:speaker:'))
        self.assertNotIn('Private-Family', json.dumps(track))
        self.assertNotIn('private-device-id', json.dumps(track))
        self.assertEqual(track['positionMs'], 12000)
        self.assertEqual(track['trackKey'], 'spotify:track:'+'a'*22)
        self.assertEqual(monitor.playback(current(), {'private-device-id': 'mac:test'})[0]['deviceId'], 'mac:test')

    def test_private_sessions_paused_ads_and_invalid_metadata_are_hidden(self):
        values = [None, {}, {'is_playing': False}]
        private = current(); private['device']['is_private_session'] = True; values.append(private)
        ad = current(); ad['currently_playing_type'] = 'ad'; values.append(ad)
        episode = current(); episode['item']['type'] = 'episode'; values.append(episode)
        bad = current(); bad['item']['duration_ms'] = None; values.append(bad)
        for value in values:
            self.assertEqual(monitor.playback(value, {}), [])

    def test_account_switches_clear_or_update_only_its_own_source(self):
        class Client:
            value = current()
            def get(self, endpoint): return copy.deepcopy(self.value)
        client, http = Client(), FakeHTTP()
        instance = monitor.SpotifyMonitor(client, 'https://site.example', 'test-only', http=http)
        instance.step(now=0)
        client.value['device']['id'] = 'second-device'
        instance.step(now=5)
        publishes = [json.loads(r[2]) for r in http.requests if r[3] == 'POST']
        self.assertEqual(len(publishes), 2)
        self.assertEqual(publishes[0]['sources'][0]['sourceId'], 'spotify:account')
        self.assertNotEqual(publishes[0]['sources'][0]['deviceId'], publishes[1]['sources'][0]['deviceId'])
        client.value = None
        instance.step(now=10)
        self.assertEqual(json.loads(http.requests[-1][2])['sources'][0]['playing'], False)
        self.assertEqual(json.loads(http.requests[-1][2])['sources'][0]['sourceId'], 'spotify:account')

    def test_external_artwork_never_receives_account_tokens(self):
        class Client:
            def get(self, endpoint): return current()
        http = FakeHTTP()
        instance = monitor.SpotifyMonitor(Client(), 'https://site.example', 'website-test-only', http=http)
        instance.step(now=0)
        image = next(r for r in http.requests if r[3] == 'GET')
        self.assertEqual(image[1], '')
        unsafe = current(); unsafe['item']['album']['images'] = [{'url': 'http://localhost/private'}]
        self.assertEqual(monitor.playback(unsafe, {})[0]['_image'], '')


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'credentials.json'
        self.values = dict(client_id='a'*32, access_token='test-access', refresh_token='test-refresh',
                           scope=auth.SCOPE, expires_at=time.time()-1)
        auth.save_private(self.path, self.values)

    def test_credentials_are_private_and_atomic(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(auth.load_private(self.path), self.values)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError): auth.load_private(self.path)

    def test_refresh_rotates_tokens_and_preserves_refresh_when_omitted(self):
        calls = []
        def request(url, **kwargs):
            calls.append((url, kwargs))
            if url.endswith('/token'):
                return dict(access_token='new-access', expires_in=3600, token_type='Bearer')
            return current()
        client = auth.SpotifyClient(self.path, request)
        client.get('me/player')
        self.assertEqual(calls[0][1]['form']['grant_type'], 'refresh_token')
        self.assertEqual(calls[1][1]['token'], 'new-access')
        saved = auth.load_private(self.path)
        self.assertEqual(saved['refresh_token'], 'test-refresh')
        client.value['expires_at'] = 0
        with patch.object(client, 'request', return_value=dict(access_token='another', refresh_token='rotated',
                expires_in=3600, token_type='Bearer')):
            client.refresh()
        self.assertEqual(auth.load_private(self.path)['refresh_token'], 'rotated')

    def test_failed_refresh_keeps_prior_credentials(self):
        def request(url, **kwargs): raise auth.SpotifyError(429, 120)
        client = auth.SpotifyClient(self.path, request)
        with self.assertRaises(auth.SpotifyError) as error: client.get('me/player')
        self.assertEqual(error.exception.retry_after, 120)
        self.assertEqual(auth.load_private(self.path), self.values)

    def test_401_refreshes_once_and_retries(self):
        self.values['expires_at'] = time.time()+3600
        auth.save_private(self.path, self.values)
        calls = []
        def request(url, **kwargs):
            calls.append(url)
            if len(calls) == 1: raise auth.SpotifyError(401)
            if url.endswith('/token'): return dict(access_token='fresh', expires_in=3600, token_type='Bearer')
            return None
        client = auth.SpotifyClient(self.path, request)
        self.assertIsNone(client.get('me/player'))
        self.assertEqual(len(calls), 3)

    def test_scope_is_required_and_arbitrary_token_destinations_are_rejected(self):
        with self.assertRaises(ValueError): auth.token_values(dict(access_token='a', refresh_token='b',
            token_type='Bearer', expires_in=3600, scope='user-modify-playback-state'), {})
        with self.assertRaises(ValueError): auth.request_json('https://example.test/', token='test-only')



class CallbackHostTests(unittest.TestCase):
    def test_loopback_aliases_used_by_browsers_and_tunnels(self):
        for host in ('127.0.0.1:8765', 'localhost:8765', '[::1]:8765', '127.0.0.1', 'LOCALHOST:8765'):
            self.assertTrue(auth.valid_callback_host(host), host)

    def test_remote_hosts_and_ambiguous_authorities_are_rejected(self):
        for host in (None, '', 'example.test:8765', 'localhost.example.test:8765',
                     '127.0.0.1:1234', 'user@127.0.0.1:8765', 'localhost:8765/path',
                     'localhost:8765?query', 'localhost:8765#fragment', '[broken', 'localhost:invalid'):
            self.assertFalse(auth.valid_callback_host(host), host)

    def test_login_normalizes_entry_host_and_validates_oauth_state_before_saving(self):
        import io
        from email.message import Message
        from urllib.parse import parse_qs, urlsplit
        test = self
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'credentials.json'

            class Server:
                def __init__(self, address, handler):
                    test.assertEqual(address, ('127.0.0.1', 8765))
                    self.handler = handler
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def call(self, host, route):
                    request = object.__new__(self.handler)
                    request.path = route
                    request.headers = Message()
                    request.headers['Host'] = host
                    request.wfile = io.BytesIO()
                    result = {}
                    request.send_response = lambda status: result.update(status=status)
                    request.send_header = lambda key, value: result.update({key: value})
                    request.end_headers = lambda: None
                    request.do_GET()
                    return result
                def handle_request(self):
                    root = self.call('localhost:8765', '/')
                    test.assertEqual(root['Location'], 'http://127.0.0.1:8765/')
                    test.assertEqual(self.call('attacker.example:8765', '/')['status'], 400)
                    login = self.call('127.0.0.1:8765', '/')
                    query = parse_qs(urlsplit(login['Location']).query)
                    test.assertEqual(query['redirect_uri'], [auth.REDIRECT])
                    test.assertEqual(query['code_challenge_method'], ['S256'])
                    test.assertEqual(query['scope'], [auth.SCOPE])
                    bad = self.call('127.0.0.1:8765', '/callback?code=test-only&state=wrong')
                    test.assertEqual(bad['status'], 400)
                    test.assertFalse(path.exists())
                    good = self.call('127.0.0.1:8765', '/callback?code=test-only&state='+query['state'][0])
                    test.assertEqual(good['status'], 200)

            response = dict(access_token='test-access', refresh_token='test-refresh',
                            expires_in=3600, token_type='Bearer', scope=auth.SCOPE)
            with patch.object(auth, 'HTTPServer', Server), patch.object(auth, 'request_json', return_value=response) as exchange:
                auth.authorization('a'*32, path)
            test.assertEqual(exchange.call_count, 1)
            test.assertEqual(auth.load_private(path)['access_token'], 'test-access')

class SpotifyHistoryTests(unittest.TestCase):
    def test_observed_hour_reaches_current_seven_day_stats(self):
        import datetime as dt
        from music_assistant_monitor import History
        import listening

        class Client:
            value = current()
            def get(self, endpoint): return copy.deepcopy(self.value)

        with tempfile.TemporaryDirectory() as directory:
            history = History(str(Path(directory)/'history.db'), table='spotify_observations')
            client = Client()
            client.value['item']['duration_ms'] = 3600000
            instance = monitor.SpotifyMonitor(client, 'https://site.example', 'test-only',
                                              http=FakeHTTP(), history=history)
            started = round(time.time()*1000)-7200000
            for seconds in range(0, 3601, 5):
                client.value['progress_ms'] = seconds*1000
                with patch('music_assistant_monitor.time.time', return_value=started/1000+seconds):
                    instance.step(now=seconds)
            totals = listening.aggregate(history.db, dt.datetime.now(dt.timezone.utc).date(), include_today=True)
            self.assertEqual(totals['ranges']['7']['listenedMs'], 3600000)
            self.assertEqual(totals['ranges']['7']['plays'], 1)
            self.assertEqual(totals['ranges']['7']['albums'][0]['name'], 'Album')
            history.db.close()

    def test_collectors_do_not_clear_each_others_durable_observations(self):
        from music_assistant_monitor import History
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory)/'history.db')
            ma, spotify = History(path), History(path, table='spotify_observations')
            track = monitor.playback(current(), {})[0]
            stamp = round(time.time()*1000)-60000
            spotify.observe([track], {'spotify:account'}, stamp)
            ma.observe([], set(), stamp)
            self.assertEqual(ma.db.execute('SELECT count(*) FROM spotify_observations').fetchone()[0], 1)
            spotify.db.close()
            spotify = History(path, table='spotify_observations')
            track['positionMs'] += 40000
            spotify.observe([track], {'spotify:account'}, stamp+40000)
            event = json.loads(spotify.db.execute('SELECT payload FROM listens').fetchone()[0])
            self.assertEqual(event['listenedMs'], 0, 'a restart gap must not count as listening')
            track['positionMs'] += 5000
            spotify.observe([track], {'spotify:account'}, stamp+45000)
            event = json.loads(spotify.db.execute('SELECT payload FROM listens').fetchone()[0])
            self.assertEqual(event['listenedMs'], 5000)
            spotify.observe([track], set(), stamp+50000)
            self.assertFalse(spotify.active, 'a preferred native source owns the device history')
            spotify.db.close(); ma.db.close()


if __name__ == '__main__': unittest.main()
