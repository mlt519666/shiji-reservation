"""Forward a fixed Cloudflare Worker to the Shiji service on loopback."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import struct
import threading
import time
from urllib.parse import urlsplit

import websocket


MAX_BODY = 16 * 1024 * 1024


def exchange(request, body, port):
    path = request['path']
    if not path.startswith('/') or path.startswith('//') or '\\' in path:
        return 400, [], b''
    if request['method'] not in {'GET', 'HEAD', 'POST', 'OPTIONS'}:
        return 405, [], b''
    connection = HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        connection.request(request['method'], path, body or None, dict(request['headers']))
        response = connection.getresponse()
        data = response.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            return 502, [], b''
        return response.status, response.getheaders(), data
    finally:
        connection.close()


def run(origin_url, token, port):
    send_lock = threading.Lock()
    stopped = threading.Event()
    with ThreadPoolExecutor(max_workers=8) as pool:
        def respond(socket, request, body):
            try:
                status, headers, data = exchange(request, body, port)
            except (OSError, ValueError, HTTPException):
                status, headers, data = 503, [('Cache-Control', 'no-store')], b''
            metadata = json.dumps(dict(id=request['id'], status=status, headers=headers)).encode()
            with send_lock:
                if not stopped.is_set():
                    try:
                        socket.send_bytes(struct.pack('!I', len(metadata)) + metadata + data)
                    except (OSError, websocket.WebSocketException):
                        pass

        def on_message(socket, frame):
            if not isinstance(frame, bytes) or len(frame) < 4 or len(frame) > MAX_BODY + 65540:
                socket.close()
                return
            size = struct.unpack_from('!I', frame)[0]
            if size > min(len(frame) - 4, 65536):
                socket.close()
                return
            try:
                metadata = json.loads(frame[4:4 + size])
                if not {'id', 'method', 'path', 'headers'} <= metadata.keys():
                    raise ValueError()
            except (ValueError, TypeError, AttributeError):
                socket.close()
                return
            pool.submit(respond, socket, metadata, frame[4 + size:])

        while True:
            stopped.clear()
            socket = websocket.WebSocketApp(
                origin_url, header={'Authorization': 'Bearer ' + token},
                on_message=on_message,
                on_open=lambda _: print('Cloudflare origin connected', flush=True),
                on_error=lambda _, error: print(type(error).__name__, flush=True),
            )
            try:
                socket.run_forever(ping_interval=60, ping_timeout=20, reconnect=0)
            finally:
                stopped.set()
            time.sleep(3)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('token_file', type=Path)
    parser.add_argument('--port', type=int, default=8143)
    args = parser.parse_args()
    target = urlsplit(args.url)
    if target.scheme != 'wss' or not target.hostname or not target.hostname.endswith('.workers.dev'):
        parser.error('A wss://…workers.dev connector URL is required')
    run(args.url, args.token_file.read_text(encoding='utf-8-sig').strip(), args.port)
