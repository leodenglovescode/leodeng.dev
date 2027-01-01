#!/usr/bin/env python3
"""Observe Spotify account playback and publish through the device coordinator."""
import argparse
import hashlib
import json
import logging
import os
import re
import signal
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from music_assistant_monitor import History, Monitor, MonitorError
from spotify_auth import SpotifyClient, SpotifyError


def playback(value, aliases):
    if not isinstance(value, dict) or value.get('is_playing') is not True:
        return []
    device, item = value.get('device') or {}, value.get('item') or {}
    # Private sessions, advertisements, episodes and missing track metadata do
    # not become public music cards or listening-history entries.
    if device.get('is_private_session') or item.get('type') != 'track' or value.get('currently_playing_type') != 'track':
        return []
    raw_id = device.get('id')
    if not isinstance(raw_id, str) or not raw_id:
        return []
    canonical = aliases.get(raw_id)
    category = str(device.get('type', '')).lower()
    kind = {'computer': 'computer', 'smartphone': 'phone', 'tablet': 'tablet', 'speaker': 'speaker',
            'tv': 'tv', 'castaudio': 'speaker', 'castvideo': 'tv', 'automobile': 'car'}.get(category, 'device')
    device_id = canonical or 'spotify:'+kind+':'+hashlib.sha256(raw_id.encode()).hexdigest()[:32]
    title, duration, position = item.get('name'), item.get('duration_ms'), value.get('progress_ms')
    artists = item.get('artists') or []
    artist = ', '.join(a['name'] for a in artists if isinstance(a, dict) and isinstance(a.get('name'), str) and a['name'])
    track_id = item.get('id')
    if (not isinstance(title, str) or not title or not artist or not isinstance(track_id, str)
            or not re.fullmatch(r'[a-zA-Z0-9]{22}', track_id) or type(duration) is not int
            or not 0 < duration <= 86400000 or type(position) is not int):
        return []
    album = item.get('album') or {}
    images = album.get('images') or []
    image = next((i.get('url') for i in reversed(images) if isinstance(i, dict) and isinstance(i.get('url'), str)
                  and urlsplit(i['url']).scheme == 'https' and urlsplit(i['url']).hostname == 'i.scdn.co'), '')
    return [{'sourceId': 'spotify:account', 'deviceId': device_id, 'sourceLabel': 'Spotify', 'playing': True,
             'trackKey': 'spotify:track:'+track_id, 'title': title[:256], 'artist': artist[:256],
             'album': str(album.get('name') or '')[:256] or None, 'durationMs': duration,
             'positionMs': max(0, min(duration, position)), 'artworkKey': None, '_image': image}]


class SpotifyMonitor(Monitor):
    def __init__(self, client, website, token, aliases=None, http=None, history=None):
        # Reuse the established publisher/heartbeat/artwork state machine. This
        # subclass performs no Music Assistant requests and has no MA token.
        super().__init__('https://api.spotify.com', 'unused', website, token, http=http, history=history)
        self.client = client
        self.device_aliases = aliases or {}
        if not isinstance(self.device_aliases, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                or not re.fullmatch(r'(?:mac|android):[a-zA-Z0-9._:-]{1,100}', value)
                for key, value in self.device_aliases.items()):
            raise ValueError('Invalid Spotify device aliases')

    def snapshot(self):
        return playback(self.client.get('me/player'), self.device_aliases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--credentials', type=Path, default=os.environ.get('SPOTIFY_CREDENTIALS_FILE', ''))
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--history-db', default=os.environ.get('SPOTIFY_HISTORY_DB', ''),
                        help='existing listening-history database; empty disables history')
    parser.add_argument('--devices', action='store_true', help='list private account devices locally without publishing')
    args = parser.parse_args()
    client = SpotifyClient(args.credentials)
    if args.devices:
        devices = client.get('me/player/devices') or {}
        print(json.dumps([{'id': d.get('id'), 'name': d.get('name'), 'type': d.get('type')}
                          for d in devices.get('devices', [])], ensure_ascii=False))
        return
    aliases = json.loads(os.environ.get('SPOTIFY_DEVICE_ALIASES', '{}'))
    history = History(args.history_db, table='spotify_observations') if args.history_db else None
    monitor = SpotifyMonitor(client, os.environ.get('NOW_PLAYING_SERVER', 'https://leodeng.dev'),
                             os.environ.get('NOW_PLAYING_TOKEN', ''), aliases, history=history)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        started, delay = time.monotonic(), 5
        try:
            tracks = monitor.step()
            if args.once:
                print(json.dumps({'playing': bool(tracks), 'devices': len(tracks)}))
                return
            delay = 5 if tracks else 15
        except SpotifyError as error:
            if history:
                history.unavailable()
            # API overload is respected; stale website playback expires while
            # backing off instead of inventing progress from old responses.
            delay = error.retry_after if error.status == 429 else 60
            logging.warning('Spotify playback unavailable (HTTP %s); retrying after %ss', error.status, delay)
            if args.once:
                raise SystemExit(1) from None
        except (MonitorError, ValueError, OSError):
            if history:
                history.unavailable()
            delay = 30
            logging.warning('Spotify monitoring unavailable; previous playback expires automatically')
            if args.once:
                raise SystemExit(1) from None
        stop.wait(max(.2, delay-(time.monotonic()-started)))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (ValueError, OSError, SpotifyError, KeyError, TypeError):
        raise SystemExit('Spotify monitor configuration or credentials unavailable') from None
