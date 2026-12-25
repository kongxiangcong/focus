"""One bounded model turn for structured candidates; no publication authority."""
import json
import queue
import shutil
import tempfile
import threading
import time
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .backends.base import Backend, BackendError, safe_backend_error


class CandidateJSONError(BackendError):
    """The backend completed its turn with malformed JSON."""


class CandidateTransportError(BackendError):
    """The backend connection failed during a turn."""


@dataclass(eq=False)
class _CandidateAttempt:
    scope: str | None
    stopped: threading.Event = field(default_factory=threading.Event)
    backend: Backend | None = None


class CandidateTurns:
    def __init__(self, backend_factory, *, guarded_factory=False):
        self.backend_factory = backend_factory
        self.guarded_factory = guarded_factory
        self.lock = threading.Lock()
        self.active = set()

    def run(self, prompt, *, instructions, timeout=900, tools=None, tool_handler=None, scope=None, cancelled=None):
        result, _ = self._run(prompt, instructions=instructions, timeout=timeout, tools=tools,
                              tool_handler=tool_handler, scope=scope, cancelled=cancelled)
        return result

    def run_streaming(self, prompt, *, instructions, on_delta, scope, timeout=90, cancelled=None, usage=None):
        deadline = time.monotonic() + timeout
        done = threading.Event()
        stopped = threading.Event()
        errors = []

        def expired():
            return stopped.is_set() or time.monotonic() >= deadline or (cancelled and cancelled())

        def forward(delta):
            if not expired():
                on_delta(delta)

        def execute():
            try:
                self._run(prompt, instructions=instructions, timeout=timeout, tools=[], on_delta=forward,
                          deadline=deadline, submission=True, scope=scope, cancelled=expired, usage=usage)
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()

        # Backend startup and close can themselves block beyond the turn deadline.
        threading.Thread(target=execute, daemon=True).start()
        try:
            while not expired():
                if done.wait(min(.1, max(0, deadline - time.monotonic()))):
                    if errors:
                        raise errors[0]
                    return
            if cancelled and cancelled():
                raise InterruptedError('任务已取消。')
            raise TimeoutError('任务等待超时。')
        finally:
            if not done.is_set():
                stopped.set()
                self.cancel(scope=scope, immediate=True, background=True)

    def run_structured_json(self, prompt, *, instructions, timeout, image=None, cancelled=None):
        options = dict(instructions=instructions, timeout=timeout, tools=[], inspection=True, image=image)
        if cancelled is None:
            return self._run(prompt, **options)
        if cancelled():
            raise InterruptedError('任务已取消。')
        # A cancelled upload must not wait for a stuck backend startup or
        # shutdown. Never interrupt a different link in the other slot.
        scope = uuid.uuid4().hex
        deadline = time.monotonic() + timeout
        stopped = threading.Event()
        result = queue.Queue(maxsize=1)

        def execute():
            try:
                result.put((self._run(prompt, **options, scope=scope, cancelled=stopped.is_set), None))
            except Exception as exc:
                result.put((None, exc))

        threading.Thread(target=execute, daemon=True).start()
        try:
            while time.monotonic() < deadline:
                if cancelled():
                    raise InterruptedError('任务已取消。')
                try:
                    value, error = result.get(timeout=max(.001, min(.1, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if error:
                    raise error
                if time.monotonic() < deadline:
                    return value
            raise TimeoutError('任务等待超时。')
        finally:
            stopped.set()
            self.cancel(scope=scope, immediate=True, background=True)

    def run_submission(self, prompt, *, instructions, tool, scope, timeout, cancelled=None, usage=None):
        """Only a single tool submission may produce data. Bound setup and cleanup too."""
        deadline = time.monotonic() + timeout
        answers = []
        usage = usage if usage is not None else {}
        result = queue.Queue(maxsize=1)
        expired = threading.Event()

        def stopped():
            return expired.is_set() or (cancelled and cancelled())

        def submit(name, arguments):
            if answers:
                raise ValueError('Only one submission is accepted.')
            answers.append(arguments)
            result.put((arguments, None))
            return {'accepted': True}

        def expire():
            expired.set()
            self.cancel(scope=scope, immediate=True, background=True)

        watchdog = threading.Timer(timeout, expire)
        watchdog.daemon = True

        def execute():
            try:
                self._run(prompt, instructions=instructions, timeout=timeout, tools=[tool], scope=scope,
                          tool_handler=submit, cancelled=stopped, deadline=deadline, submission=True, usage=usage)
                if len(answers) != 1:
                    raise CandidateJSONError('Missing tool submission.')
            except Exception as exc:
                if not answers:
                    result.put((None, exc))
            finally:
                watchdog.cancel()

        watchdog.start()
        threading.Thread(target=execute, daemon=True).start()
        try:
            while time.monotonic() < deadline:
                if expired.is_set():
                    raise TimeoutError('任务等待超时。')
                if stopped():
                    raise InterruptedError('任务已取消。')
                try:
                    value, error = result.get(timeout=max(.001, min(.1, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if error:
                    raise error
                if time.monotonic() < deadline:
                    return value, usage.get('totalTokens')
            raise TimeoutError('任务等待超时。')
        finally:
            if not answers:
                expire()
            # The independently bounded tail can still receive native billing usage
            # after the authoritative tool submission has reached the reader.

    def _run(self, prompt, *, instructions, timeout, tools, tool_handler=None, scope=None, cancelled=None,
             inspection=False, image=None, deadline=None, submission=False, usage=None, on_delta=None):
        if cancelled and cancelled():
            raise InterruptedError('任务已取消。')
        deadline = time.monotonic() + timeout if inspection else deadline
        with tempfile.TemporaryDirectory(prefix='focus-candidate-') as directory:
            backend = None
            attempt = _CandidateAttempt(scope)
            stopped = attempt.stopped
            with self.lock:
                self.active.add(attempt)

            def track(runtime):
                with self.lock:
                    attempt.backend = runtime
                    if stopped.is_set():
                        raise InterruptedError('任务已取消。')

            try:
                factory_options = {}
                if deadline is not None and self.guarded_factory:
                    factory_options.update(deadline=deadline, cancelled=stopped.is_set, on_probe_backend=track)
                backend = self.backend_factory(workspace=Path(directory), purpose='candidate', tools=tools,
                                               **factory_options)
                track(backend)
                options = {}
                if deadline is not None:
                    backend.deadline = deadline
                    if time.monotonic() >= deadline:
                        raise TimeoutError('任务等待超时。')
                if stopped.is_set() or (cancelled and cancelled()):
                    raise BackendError('任务已取消。')
                backend.open_session(None, instructions=instructions)
                if stopped.is_set() or (cancelled and cancelled()):
                    raise InterruptedError('摘要已取消。')
                if inspection and image is not None and backend.image_input:
                    attachment = Path(directory) / ('figure' + image.suffix.lower())
                    shutil.copyfile(image, attachment)
                    options['images'] = (attachment,)
                backend.start_turn(prompt=prompt, **options)
                messages = {}
                streamed = set()
                if deadline is None:
                    deadline = time.monotonic() + timeout
                while not backend.closed and time.monotonic() < deadline:
                    if cancelled and cancelled():
                        raise InterruptedError('摘要已取消。')
                    try:
                        event = backend.events.get(timeout=min(1, max(.01, deadline-time.monotonic())))
                    except queue.Empty:
                        continue
                    if stopped.is_set():
                        raise BackendError('任务已取消。')
                    if time.monotonic() >= deadline:
                        break
                    method, params = event.get('method'), event.get('params', {})
                    if 'id' in event:
                        if method == 'tool/call' and tool_handler and params.get('tool') in {t['name'] for t in tools or []}:
                            try:
                                value = tool_handler(params['tool'], params.get('arguments', {}))
                                result = {'success': True, 'text': json.dumps(value, ensure_ascii=False)}
                            except Exception:
                                result = {'success': False, 'text': '检索失败或请求不在允许范围内。'}
                            backend.send({'id': event['id'], 'result': result})
                        else:
                            backend.send({'id': event['id'], 'error': {'message': 'Candidate tools are disabled.'}})
                    elif method == 'usage' and usage is not None:
                        count = params.get('totalTokens')
                        if type(count) is int and count >= 0:
                            usage['totalTokens'] = count
                            if usage.get('observeTokens'):
                                usage['observeTokens'](count)
                    elif method == 'message/delta':
                        key = params['itemId']
                        delta = params.get('delta', '')
                        if on_delta and delta:
                            streamed.add(key)
                            on_delta(delta)
                        else:
                            messages[key] = messages.get(key, '') + delta
                    elif method == 'message/completed':
                        key = params['itemId']
                        if on_delta:
                            if key not in streamed and params.get('text'):
                                on_delta(params['text'])
                                streamed.add(key)
                        else:
                            messages[key] = params.get('text', '')
                    elif method == '_transport_error':
                        raise CandidateTransportError(safe_backend_error(params.get('message')))
                    elif method == 'turn/completed':
                        if params.get('status') != 'completed':
                            raise BackendError(safe_backend_error(params.get('error')))
                        if submission:
                            return None, False
                        try:
                            raw = list(messages.values())[-1].strip() if messages else ''
                            fenced = re.fullmatch(r'```(?:json)?\s*\n(.*)\n```', raw, flags=re.S)
                            return json.loads(fenced.group(1) if fenced else raw), bool(options.get('images'))
                        except json.JSONDecodeError as exc:
                            raise CandidateJSONError(f'Runtime 未返回合法 JSON（第 {exc.lineno} 行，第 {exc.colno} 列）。') from exc
                if time.monotonic() >= deadline:
                    raise TimeoutError('任务等待超时。')
                raise BackendError('任务已取消或连接已关闭。')
            except (BackendError, InterruptedError) as exc:
                if stopped.is_set():
                    raise BackendError('任务已取消。') from exc
                if inspection and time.monotonic() >= deadline:
                    raise TimeoutError('任务等待超时。') from exc
                raise
            finally:
                try:
                    if backend:
                        backend.close()
                finally:
                    with self.lock:
                        self.active.discard(attempt)

    def cancel(self, *, scope=None, immediate=False, background=False):
        with self.lock:
            attempts = [attempt for attempt in self.active if (scope is None or attempt.scope == scope)
                        and not attempt.stopped.is_set()]
            for attempt in attempts:
                attempt.stopped.set()
            backends = [attempt.backend for attempt in attempts if attempt.backend is not None]
        def stop_active():
            for backend in backends:
                try:
                    if not immediate:
                        backend.interrupt()
                finally:
                    backend.close()

        if backends and background:
            threading.Thread(target=stop_active, daemon=True).start()
        else:
            stop_active()
        return bool(attempts)
