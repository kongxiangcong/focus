"""Same-origin HTTP + SSE boundary. Intended for one trusted owner, one workspace."""
import hmac
import hashlib
import json
import mimetypes
import os
import re
import secrets
import select
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .core_bridge import ROOT, WorkspaceError
from .public_web import LinkError
from .configuration import BackendBusyError
from core.ingestion import MARKDOWN_SUFFIXES


FILE_POSTS = ('/library/inbox', '/reader/upload')


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, service, token=None, public_origin=None):
        self.service = service
        self.transfers = {}
        self.transfers_lock = threading.Lock()
        self.workbench = service if hasattr(service, 'operation') and hasattr(service, 'binding') else None
        self.token = token or secrets.token_urlsafe(32)
        self.public_origin = public_origin
        self.local_access = token is None and public_origin is None and address[0] in ('127.0.0.1', 'localhost')
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def handle(self):
        # Browser aborts also occur while reading the next keep-alive request
        # or sending an error response after the tab has already closed.
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def log_message(self, format, *args):
        # Do not log query strings, user content, paths or credentials.
        pass

    def _send(self, status, value, *, content_type='application/json; charset=utf-8', headers=None, cache_control='no-store'):
        data = json.dumps(value, ensure_ascii=False).encode() if content_type.startswith('application/json') else value
        response = (status, bytes(data), content_type, tuple((headers or {}).items()), cache_control)
        if self._defer_response:
            self._pending_response = response
            return
        self._write_response(*response)

    _defer_response = False

    def _write_response(self, status, data, content_type, headers, cache_control):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', cache_control)
        self.send_header('X-Content-Type-Options', 'nosniff')
        if self.close_connection:
            self.send_header('Connection', 'close')
        for name, val in headers:
            self.send_header(name, val)
        self.end_headers()
        self.wfile.write(data)
        if self.close_connection and status >= 400 and self._upload_left > 0:
            self._finish_rejected_upload()

    def _finish_rejected_upload(self):
        # Closing with unread bytes resets TCP on Windows. Send the error
        # first, then discard only in-flight bytes for a short, bounded time.
        try:
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + .5
            while self._upload_left > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.connection.settimeout(min(.1, left))
                chunk = self.rfile.read1(min(self._upload_left, 65536))
                if not chunk:
                    break
                self._upload_left -= len(chunk)
        except OSError:
            pass  # the peer has stopped sending

    def _authorized(self):
        if self.server.local_access and self.client_address[0] in ('127.0.0.1', '::1'):
            return True
        cookie = dict(pair.strip().split('=', 1) for pair in self.headers.get('Cookie', '').split(';') if '=' in pair)
        credential = self.headers.get('Authorization', '').removeprefix('Bearer ') or cookie.get('focus_host', '')
        return hmac.compare_digest(credential, self.server.token)

    def _origin_ok(self):
        # Strict Host check defeats DNS rebinding; no wildcard CORS.
        host = self.headers.get('Host', '')
        port = self.server.server_port
        allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if self.server.public_origin:
            allowed.add(urlsplit(self.server.public_origin).netloc)
        if host not in allowed:
            return False
        origin = self.headers.get('Origin')
        return origin is None or origin in {f'http://127.0.0.1:{port}', f'http://localhost:{port}', self.server.public_origin}

    def _read_request(self, limit):
        length = int(self.headers.get('Content-Length', '0'))
        if length < 0 or length > limit:
            raise ValueError('Invalid request size')
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError('请求传输中断，请重试。')
        return data

    def _body(self):
        if not self._request_data:
            raise ValueError('Invalid request size')
        value = json.loads(self._request_data)
        if not isinstance(value, dict):
            raise ValueError('Expected a JSON object')
        return value

    def do_GET(self):
        self._handle('GET')

    def do_DELETE(self):
        self._handle('DELETE')

    def do_POST(self):
        self._handle('POST')

    def _handle(self, method):
        try:
            self._upload_left = 0
            self.connection.settimeout(30)
            if not self._origin_ok():
                self.close_connection = True
                self._send(403, {'ok': False, 'error': {'code': 'invalid-request', 'message': 'Origin/Host rejected', 'retryable': False}})
                return
            path = urlsplit(self.path).path
            if path.startswith(('/reader/', '/library/')):
                login = method == 'POST' and path == '/reader/login'
                if not login and not self._authorized():
                    self.close_connection = True
                    self._send(401, {'ok': False, 'error': {'code': 'unavailable', 'message': '请先输入 FOCUS 访问口令', 'retryable': False}})
                    return
                if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) > 1:
                    raise ValueError('请使用明确的请求长度。')
                # Finish bounded requests before taking the workspace lock.
                # Rejecting a stale instance while its body is arriving can
                # reset the connection on Windows and lose the error reply.
                self._request_data = b''
                if method == 'POST' and path in FILE_POSTS:
                    self._upload_left = int(self.headers.get('Content-Length', '0'))
                elif method in ('POST', 'DELETE'):
                    self._request_data = self._read_request(16384 if path == '/library/inbox/link' else 1000000)
                if login:
                    payload = self._body()
                    if not hmac.compare_digest(str(payload.get('token', '')), self.server.token):
                        self._send(401, {'ok': False, 'error': {'code': 'unavailable', 'message': '访问口令不正确', 'retryable': False}})
                        return
                    secure = '; Secure' if (self.server.public_origin or '').startswith('https:') else ''
                    self._send(200, {'ok': True}, headers={'Set-Cookie': f'focus_host={self.server.token}; HttpOnly; SameSite=Strict; Path=/{secure}'})
                    return
                self._api(method, path)
            elif method == 'GET':
                root = ROOT / 'ui/apps/standalone/dist'
                relative = 'index.html' if path in ('/', '/library', '/reading', '/settings') else unquote(path).lstrip('/')
                target = (root / relative).resolve()
                if not target.is_relative_to(root.resolve()) or not target.is_file():
                    self._send(404, b'Build the UI with pnpm reader:build, then open /.', content_type='text/plain')
                    return
                # Vite fingerprints emitted assets; entry HTML and workspace data stay fresh.
                fingerprinted = re.fullmatch(r'assets/[^/]+-[A-Za-z0-9_-]{8}\.(?:js|css|woff2?|ttf)', relative)
                self._send(200, target.read_bytes(), content_type=mimetypes.guess_type(target)[0] or 'application/octet-stream',
                           cache_control='private, max-age=31536000, immutable' if fingerprinted else 'no-store',
                           headers={'Content-Security-Policy': "default-src 'self'; " +
                                    ("script-src 'self' 'wasm-unsafe-eval'; " if target.name.startswith('pdf.worker.') else "") +
                                    "img-src 'self' data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"})
            else:
                self._send(404, {'ok': False})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            self.close_connection = True
        except Exception as exc:
            self.close_connection = True
            if isinstance(exc, LinkError):
                self._send(422, {'ok': False, 'error': {'code': exc.error_id, 'message': str(exc),
                                                        'retryable': exc.retryable}})
                return
            if isinstance(exc, BackendBusyError):
                self._send(409, {'ok': False, 'error': {'code': 'unavailable', 'message': str(exc), 'retryable': True}})
                return
            error_id = getattr(exc, 'error_id', None)
            annotation_errors = {'note_bundle_changed': 409, 'highlight_bundle_changed': 409,
                                 'highlight_overlap': 409, 'note_sentence_overlap': 409,
                                 'highlight_request_conflict': 409, 'highlight_invalid': 400,
                                 'note_sentence_invalid': 400, 'note_selection_invalid': 400, 'highlight_not_found': 404}
            if error_id == 'clear_incomplete':
                self._send(503, {'ok': False, 'error': {'code': 'unavailable', 'message': str(exc), 'retryable': True}})
                return
            if error_id in ('reading_backup_missing', 'reading_version_missing'):
                self._send(404, {'ok': False, 'error': {'code': 'invalid-request', 'message': str(exc), 'retryable': False}})
                return
            code = error_id if error_id in annotation_errors else 'cursor-changed' if error_id in ('cursor_changed', 'reading_version_changed') else 'invalid-request' if isinstance(exc, (ValueError, WorkspaceError)) else 'unavailable'
            self._send(annotation_errors.get(code, 409 if code == 'cursor-changed' else 400 if code == 'invalid-request' else 500),
                       {'ok': False, 'error': {'code': code, 'message': str(exc), 'retryable': code == 'unavailable'}})

    def _blog(self, method, path, source_id, parts):
        """Blog Output: status, generation, per-artifact retry and the viewer document."""
        service = self.active_service
        if method == 'GET' and len(parts) == 2:
            self._send(200, {'ok': True, 'value': service.blog_status(source_id)})
            return
        if method == 'GET' and len(parts) == 3 and parts[2] == 'html':
            target = service.blog_html(source_id)
            self._send(200, target.read_bytes(), content_type='text/html; charset=utf-8',
                       headers={'Content-Disposition': 'inline; filename="index.html"',
                                'Content-Security-Policy': "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                                                           "font-src data:; script-src 'unsafe-inline'; frame-ancestors 'self'"})
            return
        if method != 'POST' or len(parts) != 3 or parts[2] not in ('generate', 'regenerate', 'cancel'):
            raise ValueError('Unknown Blog operation')
        payload = self._body()
        if parts[2] == 'cancel':
            self._send(200, {'ok': True, 'value': service.blog_cancel(source_id)})
            return
        request_id = payload.get('requestId')
        if not isinstance(request_id, str) or not request_id:
            raise ValueError('A requestId is required')
        if parts[2] == 'generate':
            result = service.blog_generate(source_id, request_id=request_id)
        else:
            artifact = payload.get('artifact')
            if artifact not in ('reading_blog', 'html', 'all'):
                raise ValueError('Invalid blog artifact; expected reading_blog, html, or all')
            result = service.blog_regenerate(source_id, artifact=artifact, request_id=request_id)
        self._send(202, {'ok': True, 'value': result})
        return

    def _api(self, method, path):
        app = self.server.workbench
        if app:
            if path == '/reader/configuration' and method == 'GET':
                self._send(200, {'ok': True, 'value': app.configuration_status()})
                return
            if path == '/reader/backend/setup' and method == 'POST':
                payload = self._body()
                self._send(200, {'ok': True, 'value': app.backend_setup(payload.get('action'), payload)})
                return
            if path == '/reader/workspace':
                if method == 'GET':
                    value = app.status()
                else:
                    payload = self._body()
                    value = app.bind(payload, expected_generation=payload.get('generation', ''))
                self._send(200, {'ok': True, 'value': value})
                return
            if path == '/reader/workspace/pick' and method == 'POST':
                self._body()
                self._send(200, {'ok': True, 'value': app.choose_directory()})
                return
            instance = self.headers.get('X-FOCUS-Instance') or parse_qs(urlsplit(self.path).query).get('instance', [None])[0]
            if path == '/reader/configuration' and method == 'POST':
                result = app.save_backend_configuration(instance, self._body())
                self._send(200, {'ok': True, 'value': result})
                return
            if path == '/reader/events':
                with app.lock:
                    self.active_service = app.require_instance(instance)
                self._business_api(method, path)
            else:
                upload = method == 'POST' and (path in FILE_POSTS or path == '/library/inbox/link')
                operation = app.upload_operation if upload else app.operation
                with operation(instance) as service:
                    self.active_service = service
                    # Freeze the reply under admission. A slow client must not
                    # keep the workspace locked while the socket drains.
                    self._defer_response = True
                    self._pending_response = None
                    try:
                        self._business_api(method, path)
                        response = self._pending_response
                    finally:
                        self._defer_response = False
                        self._pending_response = None
                        self.active_service = None
                self._write_response(*response)
        else:
            self.active_service = self.server.service
            self._business_api(method, path)

    def _receive_upload(self, service, path):
        # The transfer lives only for the duration of this POST. No Inbox or
        # workspace state is needed to show progress before admission.
        token = self.headers.get('X-FOCUS-Transfer')
        if token is None:
            return self._upload(service, path, lambda *args: None)
        if not re.fullmatch(r'[0-9a-f-]{36}', token):
            raise ValueError('上传标识无效。')
        key = (id(service), token)
        with self.server.transfers_lock:
            if key in self.server.transfers:
                raise ValueError('该上传请求已在处理中。')
            self.server.transfers[key] = None

        def progress(stage, completed=0, total=0):
            with self.server.transfers_lock:
                self.server.transfers[key] = {'stage': stage, 'completed': completed, 'total': total}

        try:
            self._upload(service, path, progress)
        finally:
            with self.server.transfers_lock:
                del self.server.transfers[key]

    def _write_upload(self, target, progress=None):
        total = self._upload_left
        with target.open('xb') as out:
            if progress:
                progress('upload', 0, total)
            while self._upload_left:
                data = self.rfile.read(min(self._upload_left, 65536))
                if not data:
                    raise ValueError('文件传输中断，请重新上传。')
                self._upload_left -= len(data)
                out.write(data)
                if progress:
                    progress('upload', total - self._upload_left, total)

    def _upload(self, service, path, progress):
        if path == '/library/inbox/link':
            payload = self._body()
            topic = payload.get('topicTitle')
            if topic is not None and (not isinstance(topic, str) or not topic.strip() or len(topic) > 120):
                raise ValueError('专题名称无效。')
            def disconnected():
                try:
                    return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
                except OSError:
                    return True
            result = service.inbox_stage_link(payload.get('url'), topic_title=topic, topic_id=payload.get('topicId'),
                                              cancelled=disconnected, progress=progress)
            self._send(201, {'ok': True, 'value': result})
            return
        else:
            name = parse_qs(urlsplit(self.path).query).get('name', [''])[0]
            suffix = Path(name).suffix.lower()
            if Path(name).name != name or '\\' in name or len(name) > 180 or suffix not in ('.pdf', '.html', *MARKDOWN_SUFFIXES):
                raise ValueError('请选择 PDF、SingleFile HTML 或 Markdown。')
            fields = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            topic = fields.get('topic', [None])[0]
            topic_id = fields.get('topicId', [None])[0]
            if topic is not None and (not topic.strip() or len(topic) > 120):
                raise ValueError('专题名称无效。')
            minimum = 1 if suffix in MARKDOWN_SUFFIXES else 4
            if not minimum <= self._upload_left <= 200 * 1024 * 1024:
                raise ValueError(f'文件大小须为 {minimum} 字节到 200 MB。')
            upload_id = uuid.uuid4().hex
            root = (service.workspace / 'uploads' / upload_id).resolve()
            if not root.is_relative_to(service.workspace):
                raise ValueError('Upload directory is outside the Workspace')
            root.mkdir(parents=True)
            target = root / name
            try:
                self._write_upload(target, progress)
                progress('stage')
                if suffix == '.pdf':
                    with target.open('rb') as stream:
                        if stream.read(4) != b'%PDF':
                            raise ValueError('文件内容不是 PDF。')
                result = service.inbox_stage_file(target, topic_title=topic, topic_id=topic_id)
            finally:
                target.unlink(missing_ok=True)
                root.rmdir()
            self._send(201, {'ok': True, 'value': result})
            return

    def _business_api(self, method, path):
        service = self.active_service
        if method == 'POST' and path == '/reader/status/clear':
            payload = self._body()
            value = service.clear_finished_statuses(payload.get('requestId'), payload.get('clearableStatusTokens'))
            self._send(200, {'ok': True, 'value': value})
            return
        if method == 'GET' and path == '/reader/events':
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.close_connection = True
            generation = -1
            explanation_seq = int(self.headers.get('Last-Event-ID', 0) or 0)
            page_generation = -1
            while not service.shutting_down:
                # Coalesce absolute replacements to at most one frame per 16 ms.
                # This wait never owns the session lock.
                if generation >= 0:
                    time.sleep(.016)
                if self.server.workbench and self.server.workbench.host is not service:
                    self.wfile.write(b'event: workspace-changed\ndata: {}\n\n')
                    self.wfile.flush()
                    break
                with service.condition:
                    if generation == service.generation and explanation_seq == service.explanation_seq:
                        service.condition.wait(timeout=10)
                    if service.shutting_down:
                        break
                    events = [e for e in service.explanation_events if e['seq'] > explanation_seq]
                    explanation_seq = service.explanation_seq
                    heartbeat = generation == service.generation
                    update = None if heartbeat else service.text_event(page_generation, generation)
                # Projection and JSON encoding must not own the session lock.
                if heartbeat:
                    frame = b': heartbeat\n\n'
                elif update is not None:
                    generation = update['revision']
                    frame = ('event: text\ndata: ' + json.dumps(update, ensure_ascii=False) + '\n\n').encode()
                else:
                    try:
                        page_generation, window = service.event_snapshot()
                        generation = window['revision']
                        value = {'ok': True, 'value': window}
                    except Exception as exc:
                        value = {'ok': False, 'error': {'code': 'invalid-response', 'message': str(exc), 'retryable': False}}
                    frame = ('event: snapshot\ndata: ' + json.dumps(value, ensure_ascii=False) + '\n\n').encode()
                if self.server.workbench and self.server.workbench.host is not service:
                    self.wfile.write(b'event: workspace-changed\ndata: {}\n\n')
                    self.wfile.flush()
                    break
                for event in events:
                    self.wfile.write((f"id: {event['seq']}\nevent: chunk-explanation\ndata: "
                                      + json.dumps(event, ensure_ascii=False) + '\n\n').encode())
                self.wfile.write(frame)
                self.wfile.flush()
                if not heartbeat and update is None and not value['ok']:
                    break
            return
        if method == 'GET' and path.startswith('/reader/figures/'):
            source, version, filename = unquote(path[len('/reader/figures/'):]).split('/', 2)
            with service.lock:
                data = service.figure_recovery.read(source, version, filename)
            self._send(200, data, content_type='image/jpeg')
            return
        if method == 'GET' and path.startswith('/reader/assets/'):
            source, relative = unquote(path[len('/reader/assets/'):]).split('/', 1)
            expected = parse_qs(urlsplit(self.path).query).get('bundle', [None])[0]
            with service.lock:
                target = service.core.image(source, relative, bundle_version=expected)
                data = target.read_bytes()
                if expected and service.core.image(source, relative, bundle_version=expected) != target:
                    raise WorkspaceError('source_bundle_changed', '图片原文版本已改变，请重新打开。')
            self._send(200, data, content_type=mimetypes.guess_type(target)[0] or 'image/png')
            return
        if method == 'GET' and path.startswith('/reader/historical-assets/'):
            source, version, relative = unquote(path[len('/reader/historical-assets/'):]).split('/', 2)
            target = service.core.historical_image(source, version, relative)
            self._send(200, target.read_bytes(), content_type=mimetypes.guess_type(target)[0] or 'image/png')
            return
        if method == 'GET' and path == '/library/topics':
            result = service.library_topics()
        elif method == 'POST' and path == '/library/topics':
            result = service.library_manage('create-topic', title=self._body().get('title'))
        elif method == 'POST' and path.startswith('/library/topics/'):
            parts = path[len('/library/topics/'):].split('/')
            if len(parts) != 2 or parts[1] not in ('rename', 'attach', 'detach', 'reorder', 'delete'):
                raise ValueError('Unknown Topic operation')
            payload = self._body()
            result = service.library_manage(parts[1], topic_id=unquote(parts[0]), title=payload.get('title'),
                                            source_id=payload.get('sourceId'), source_ids=payload.get('sourceIds'))
        elif method == 'POST' and path.startswith('/library/sources/') and path.endswith('/title'):
            source_id = unquote(path[len('/library/sources/'):-len('/title')])
            result = service.library_manage('title', source_id=source_id, title=self._body().get('title'))
        elif method == 'GET' and path == '/library/inbox':
            result = service.inbox_items()
        elif method == 'GET' and path == '/library/batches':
            result = service.batch_list()
        elif method == 'POST' and path == '/library/batches':
            payload = self._body()
            result = service.batch_start(payload.get('itemIds'), request_id=payload.get('requestId'),
                                         generate_blog=payload.get('generateBlog', True),
                                         prepare_reading=payload.get('prepareReading', False))
        elif method == 'POST' and path.startswith('/library/batches/'):
            parts = path[len('/library/batches/'):].split('/')
            if len(parts) != 2:
                raise ValueError('Unknown batch operation')
            payload = self._body()
            result = service.batch_control(unquote(parts[0]), parts[1], request_id=payload.get('requestId'), item_id=payload.get('itemId'), risk_choice_id=payload.get('riskChoiceId'))
        elif method == 'GET' and path == '/library/sources':
            result = service.library_sources()
        elif method == 'GET' and path == '/library/inbox/transfer':
            key = (id(service), self.headers.get('X-FOCUS-Transfer'))
            with self.server.transfers_lock:
                result = self.server.transfers.get(key)
        elif method == 'POST' and path in ('/library/inbox', '/library/inbox/link'):
            self._receive_upload(service, path)
            return
        elif path.startswith('/library/sources/'):
            parts = path[len('/library/sources/'):].split('/')
            source_id = unquote(parts[0])
            if len(parts) >= 2 and parts[1] == 'blog':
                self._blog(method, path, source_id, parts)
                return
            if len(parts) >= 2 and parts[1] == 'notes':
                if method == 'POST' and len(parts) == 2:
                    result = service.source_note_create(source_id, self._body())
                    self._send(201, {'ok': True, 'value': result})
                    return
                if method == 'GET' and len(parts) == 4 and parts[2] == 'requests':
                    version = parse_qs(urlsplit(self.path).query).get('readingVersion', [None])[0]
                    self._send(200, {'ok': True, 'value': service.source_note_request(source_id, unquote(parts[3]),
                        reading_version=int(version) if version else None)})
                    return
                if method == 'POST' and len(parts) == 4 and parts[3] in ('edit', 'delete', 'undo'):
                    result = service.source_note_change(source_id, unquote(parts[2]), self._body(), parts[3])
                    self._send(200, {'ok': True, 'value': result})
                    return
                raise ValueError('Unknown Source Note operation')
            if len(parts) >= 2 and parts[1] == 'highlights':
                if method == 'POST' and len(parts) == 2:
                    result = service.source_highlight_create(source_id, self._body())
                    self._send(201, {'ok': True, 'value': result})
                    return
                if method == 'GET' and len(parts) == 4 and parts[2] == 'requests':
                    version = parse_qs(urlsplit(self.path).query).get('readingVersion', [None])[0]
                    self._send(200, {'ok': True, 'value': service.source_highlight_request(source_id, unquote(parts[3]),
                        reading_version=int(version) if version else None)})
                    return
                if method == 'POST' and len(parts) == 4 and re.fullmatch(r'[0-9a-f]{32}', parts[2]) and parts[3] in ('delete', 'undo'):
                    result = service.source_highlight_change(source_id, parts[2], parts[3], self._body())
                    self._send(200, {'ok': True, 'value': result})
                    return
                raise ValueError('Unknown Reading Highlight operation')
            if len(parts) >= 2 and parts[1] == 'preparation':
                if method == 'GET' and len(parts) == 2:
                    self._send(200, {'ok': True, 'value': service.snapshot()['preparations'].get(source_id)})
                    return
                if method == 'POST' and len(parts) == 3:
                    payload = self._body()
                    if parts[2] == 'resume':
                        result = service.resume_preparation(source_id, request_id=payload.get('requestId'))
                    elif parts[2] == 'dismiss':
                        result = service.dismiss_preparation(source_id, payload)
                    elif parts[2] == 'cancel':
                        result = service.cancel_preparation(source_id, request_id=payload.get('requestId'))
                    elif parts[2] == 'glossary':
                        result = service.revise_candidate_glossary(source_id, payload)
                    else:
                        raise ValueError('Unknown Reading Preparation operation')
                    self._send(200, {'ok': True, 'value': result})
                    return
                raise ValueError('Unknown Reading Preparation operation')
            if len(parts) == 2 and parts[1] == 'completion' and method == 'POST':
                self._send(200, {'ok': True, 'value': service.complete_source(source_id, self._body())})
                return
            if len(parts) == 2 and parts[1] == 'document' and method == 'GET':
                self._send(200, {'ok': True, 'value': service.source_document(source_id)})
                return
            if len(parts) == 2 and parts[1] == 'reading-versions' and method == 'GET':
                self._send(200, {'ok': True, 'value': service.list_reading_versions(source_id)})
                return
            if len(parts) == 4 and parts[1] == 'reading-versions' and parts[3] == 'select' and method == 'POST':
                self._body()
                self._send(200, {'ok': True, 'value': service.switch_reading_version(source_id, int(parts[2]))})
                return
            if len(parts) == 4 and parts[1] == 'reading-versions' and parts[3] == 'backup' and method == 'GET':
                version = int(parts[2])
                self._send(200, {'ok': True, 'value': service.reading_version_backup(source_id, version)})
                return
            if len(parts) == 2 and parts[1] == 'reading-bookmark' and method in ('GET', 'POST'):
                value = parse_qs(urlsplit(self.path).query).get('readingVersion', [None])[0]
                self._send(200, {'ok': True, 'value': service.reading_view_bookmark(source_id,
                    reading_version=int(value) if value else None, payload=self._body() if method == 'POST' else None)})
                return
            if len(parts) == 2 and parts[1] == 'opening' and method in ('GET', 'POST'):
                if method == 'POST':
                    self._body()
                version = parse_qs(urlsplit(self.path).query).get('readingVersion', [None])[0]
                self._send(200, {'ok': True, 'value': service.source_opening(source_id, prepare=method == 'POST',
                    reading_version=int(version) if version else None)})
                return
            if len(parts) == 2 and parts[1] == 'overview' and method in ('GET', 'POST'):
                with service.lock:
                    result = (service.article_overview(source_id) if method == 'GET' else
                              service.prepare_article_overview(source_id, request_id=self._body().get('requestId')))
                self._send(200, {'ok': True, 'value': result})
                return
            if method == 'GET' and len(parts) == 4 and parts[1] == 'historical' and parts[3] == 'content':
                target = service.core.historical_content(source_id, parts[2])
                self._send(200, target.read_bytes(), content_type='text/markdown; charset=utf-8')
                return
            if method == 'GET' and len(parts) >= 3 and parts[1] == 'images':
                target = service.core.image(source_id, unquote('/'.join(parts[1:])))
                self._send(200, target.read_bytes(), content_type=mimetypes.guess_type(target)[0] or 'image/png')
                return
            elif method == 'GET' and len(parts) == 2 and parts[1] in ('original', 'content'):
                params = parse_qs(urlsplit(self.path).query)
                target = service.core.source_resource(source_id, parts[1], bundle_version=params.get('bundle', [None])[0])
                content_type = 'text/markdown; charset=utf-8' if parts[1] == 'content' or target.suffix.lower() == '.md' else mimetypes.guess_type(target)[0] or 'application/octet-stream'
                headers = {'Content-Disposition': ('inline; filename="' + target.name.replace('"', '') + '"')}
                if parts[1] == 'original' and target.suffix.lower() == '.html':
                    # Preserve original bytes without granting saved pages Host privileges.
                    headers['Content-Security-Policy'] = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'"
                data = target.read_bytes()
                expected = params.get('pdfHash', [None])[0]
                if expected and hashlib.sha256(data).hexdigest() != expected:
                    raise WorkspaceError('source_bundle_changed', '原版 PDF 已更新，请重新打开。')
                self._send(200, data, content_type=content_type,
                           headers=headers)
                return
            elif method == 'POST' and parts[1:] == ['chunk-explanation']:
                result = service.request_chunk_explanation(source_id, self._body())
            elif method == 'POST' and parts[1:] == ['chunk-explanation', 'cancel']:
                result = service.cancel_chunk_explanation(source_id, self._body().get('taskId'))
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'visual-displayed':
                result = service.acknowledge_visual(source_id, self._body())
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'discuss':
                payload = self._body()
                result = service.select_discussion_source(source_id, discussion_id=payload.get('discussionId'),
                                                          selection=payload.get('selection'))
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'manage':
                result = service.save_source_details(source_id, self._body())
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'clear':
                result = service.clear_source(source_id, self._body())
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'reset-reading':
                result = service.reset_source_reading(source_id, self._body())
            elif method == 'DELETE' and len(parts) == 1:
                result = service.library_delete(source_id)
            elif method == 'GET' and len(parts) == 2 and parts[1] == 'deletion-impact':
                result = service.deletion_impact(source_id)
            elif method == 'POST' and len(parts) == 2 and parts[1] == 'activate':
                result = service.activate_reading_candidate(source_id, self._body())
            elif method == 'POST' and len(parts) == 2 and parts[1] in ('reread', 'replan', 'open'):
                payload = self._body()
                result = service.library_read(source_id, reread=parts[1] == 'reread', replan=parts[1] == 'replan',
                                              request_id=payload.get('requestId'), restore=payload.get('restore') is True)
            else:
                raise ValueError('Unknown Library operation')
        elif method == 'GET' and path == '/reader/window':
            result = service.snapshot()
        elif method == 'POST' and path == '/reader/session':
            result = service.new_session(self._body())
        elif method == 'POST' and path == '/reader/backend':
            result = service.select_backend(self._body())
        elif method == 'POST' and path == '/reader/backend/setup':
            payload = self._body()
            result = service.backend_setup(payload.get('action'), payload)
        elif method == 'POST' and path == '/reader/configuration':
            result = service.save_configuration(self._body())
        elif method == 'POST' and path == '/reader/configuration/refresh':
            self._body()
            result = service.refresh_configuration()
        elif method == 'POST' and path == '/reader/resume':
            result = service.resume_reading(self._body())
        elif method == 'POST' and path == '/reader/messages':
            result = service.start(self._body())
        elif method == 'POST' and path == '/reader/continue':
            result = service.start(self._body(), continuing=True)
        elif method == 'POST' and path == '/reader/finish':
            result = service.finish_reading(self._body())
        elif method == 'POST' and path == '/reader/reread':
            result = service.reread_reading(self._body())
        elif method == 'POST' and path.startswith('/reader/progress/'):
            parts = path[len('/reader/progress/'):].split('/')
            if len(parts) != 2 or parts[1] not in ('retry', 'edit', 'delete', 'cancel'):
                raise ValueError('Unknown Reading Progress operation')
            progress_id, operation = unquote(parts[0]), parts[1]
            payload = self._body()
            result = (service.retry_progress(progress_id, payload.get('requestId')) if operation == 'retry'
                      else service.cancel_progress(progress_id) if operation == 'cancel'
                      else service.change_progress(progress_id, payload, operation))
        elif method == 'GET' and path.startswith('/reader/requests/'):
            result = service.reading_request_result(unquote(path[len('/reader/requests/'):]))
        elif method == 'POST' and path == '/reader/review':
            payload = self._body()
            result = service.review_chunk(payload.get('sourceId'), payload.get('planId'), payload.get('chunkId'), payload.get('requestId'))
        elif method == 'GET' and path.startswith('/reader/review/'):
            parts = path[len('/reader/review/'):].split('/')
            if len(parts) != 3:
                raise ValueError('Invalid review target')
            result = service.review_chunk(*(unquote(part) for part in parts))
        elif method == 'POST' and path == '/reader/stop':
            self._body()
            result = service.stop()
        elif method == 'POST' and path == '/reader/approval':
            result = service.approve(self._body())
        elif path.startswith('/library/inbox/'):
            parts = path[len('/library/inbox/'):].split('/')
            item_id = unquote(parts[0])
            if len(parts) != 2 or method != 'POST' or parts[1] not in ('start', 'confirm', 'process', 'continue', 'cancel', 'resubmit'):
                raise ValueError('Unknown Inbox operation')
            if parts[1] == 'start':
                result = service.inbox_start(item_id, request_id=self._body().get('requestId'))
            elif parts[1] == 'confirm':
                payload = self._body()
                generate_blog = payload.get('generateBlog', False)
                if not isinstance(generate_blog, bool):
                    raise ValueError('generateBlog must be a boolean')
                result = service.inbox_confirm(item_id, generate_blog=generate_blog)
            elif parts[1] == 'cancel':
                self._body(); result = service.inbox_cancel(item_id)
            elif parts[1] == 'resubmit':
                payload = self._body()
                request_id = payload.get('requestId')
                risk_choice_id = payload.get('riskChoiceId')
                if not isinstance(request_id, str) or not isinstance(risk_choice_id, str):
                    raise ValueError('A requestId and riskChoiceId are required')
                result = service.inbox_start_process(
                    item_id, request_id=request_id, resubmit=True, risk_choice_id=risk_choice_id
                )
            else:
                payload = self._body()
                request_id = payload.get('requestId')
                if not isinstance(request_id, str):
                    raise ValueError('A requestId is required')
                result = service.inbox_start_process(item_id, request_id=request_id, continuing=parts[1] == 'continue')
            self._send(202 if parts[1] in ('process', 'continue', 'resubmit') else 200, {'ok': True, 'value': result})
            return
        elif method == 'POST' and path == '/reader/upload':
            name = parse_qs(urlsplit(self.path).query).get('name', [''])[0]
            if Path(name).name != name or '\\' in name or len(name) > 180 or Path(name).suffix.lower() not in ('.pdf', '.html', '.md', '.markdown'):
                raise ValueError('选择 PDF、单文件 HTML 或 Markdown。')
            fields = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            topic = fields.get('topic', [''])[0].strip()
            uploader = fields.get('uploader', ['孔祥聪'])[0].strip()
            if not 1 <= self._upload_left <= 200 * 1024 * 1024:
                raise ValueError('文件大小须为 1 字节到 200 MB。')
            upload_id = uuid.uuid4().hex
            base = (service.workspace / 'uploads').resolve()
            if not base.is_relative_to(service.workspace):
                raise ValueError('Upload directory is outside the Workspace')
            root = base / upload_id
            root.mkdir(parents=True)
            target = root / name
            try:
                self._write_upload(target)
                service.store.put('upload:' + upload_id, {'name': name, 'path': str(target.relative_to(service.workspace))})
            except Exception:
                target.unlink(missing_ok=True)
                root.rmdir()
                raise
            self._send(200, {'ok': True, 'value': {'attachmentId': upload_id, 'name': name}})
            return
        else:
            self._send(404, {'ok': False, 'error': {'code': 'invalid-request', 'message': 'Unknown route', 'retryable': False}})
            return
        self._send(200, {'ok': True, 'value': result})
