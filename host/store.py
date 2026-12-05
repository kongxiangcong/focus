"""Workspace discussions and business receipts; separate from Reading Records."""
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path


class Store:
    def __init__(self, directory: Path, workspace: Path, *, clock=time.time):
        from core.workspace_lifecycle import current_workspace_lease
        self.lease = current_workspace_lease(workspace)
        self.clock = clock
        self.machine_state = {}
        self._stream_index = None
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(directory / 'host.sqlite3', check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        from core.workspace_lifecycle import inspect_workspace
        identity = inspect_workspace(workspace)['workspaceId']
        bound = self.get('workspaceId')
        if bound is not None and bound != identity:
            self.db.close()
            raise ValueError('Discussion data belongs to a different workspace')
        self.put('workspaceId', identity)
        self.state = self.get('session') or {'threadId': None, 'conversation': [], 'run': None, 'requests': {}}
        self.state.setdefault('sessionId', uuid.uuid4().hex)
        self.state.setdefault('displayReading', True)
        self.state.setdefault('timeline', [])
        self.state.setdefault('resumeBackend', None)
        if (self.state.get('noteFeedback') or {}).get('status') == 'saved':
            self.state.pop('noteFeedback')
        # Native sessions are machine-local and never resumed from a backup.
        self.state['threadId'] = None
        self.state['resumeBackend'] = None
        self.save()
        run = self.state['run']
        if run and run['status'] in ('running', 'stopping', 'approval'):
            run.update(status='interrupted', error='后台已重启；上次任务已中断，请检查已落盘的更改后再发送。', approvals=[])
            run['terminalAt'] = self.clock()
            if run.get('progress'):
                run['progress']['finishedAt'] = int(time.time() * 1000)
            self.save()
        if run and run.get('runId') and run['status'] not in ('running', 'stopping', 'approval'):
            key = 'execution:' + run['runId']
            if self.get(key) is None:
                self.put(key, {'run': run})
            if run['status'] in ('failed', 'interrupted'):
                self._remember_chat_failure(run)
                self.save()

    def archive_execution(self, run):
        self.put('execution:' + run['runId'], {'run': run})
        if run['status'] in ('failed', 'interrupted'):
            self._remember_chat_failure(run)

    def _remember_chat_failure(self, run):
        self.state.setdefault('failedChatRuns', {})[run.get('sourceId') or ''] = run['runId']

    def get(self, key):
        if key.startswith('runtimeCleanup:'):
            return self.machine_state.get(key)
        with self.lock:
            row = self.db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
            value = json.loads(row[0]) if row else None
            if key == 'session' and value is not None:
                patch = self.get('streamUpdate')
                if patch is not None:
                    value['conversation'][patch['index']] = patch['message']
                    value['run'] = patch['run']
            return value

    def put(self, key, value):
        self.lease.require_current()
        if key.startswith('runtimeCleanup:'):
            self.machine_state[key] = value
            return
        def portable(item):
            if isinstance(item, dict):
                return {k: None if k in ('threadId', 'resumeBackend') else portable(v) for k, v in item.items()}
            if isinstance(item, list):
                return [portable(v) for v in item]
            return item
        with self.lock, self.db:
            if key == 'session':
                self._clear_stream_update()
            self.db.execute('INSERT OR REPLACE INTO state VALUES (?, ?)', (key, json.dumps(portable(value), ensure_ascii=False)))

    def _clear_stream_update(self):
        self.db.execute("DELETE FROM state WHERE key='streamUpdate'")
        self._stream_index = None

    def save_stream_message(self, message):
        # Checkpoint structural changes once, then commit only the active
        # message and run progress until the next full session save.
        with self.lock:
            messages = self.state['conversation']
            index = self._stream_index
            if index is None or index >= len(messages) or messages[index] is not message:
                self.save()
                self._stream_index = next(i for i, item in enumerate(messages) if item is message)
                return
            self.put('streamUpdate', {'index': index, 'message': message, 'run': self.state['run']})

    def save(self):
        self.put('session', self.state)

    def clear_discussions(self, source_id, request_id, **scope):
        self.lease.require_current()
        from .source_clear import scrub
        with self.lock, self.db:
            self.db.execute('PRAGMA secure_delete=ON')
            self._clear_stream_update()
            current = scrub(self.state, source_id, **scope)
            for key, raw in self.db.execute("SELECT key, value FROM state WHERE key LIKE 'session:%' OR key LIKE 'execution:%'").fetchall():
                self.db.execute('UPDATE state SET value=? WHERE key=?',
                    (json.dumps(scrub(json.loads(raw), source_id, **scope), ensure_ascii=False), key))
            self.db.execute('UPDATE state SET value=? WHERE key=?', (json.dumps(current, ensure_ascii=False), 'session'))
            operations = self.get('sourceClears')
            operations[request_id]['status'] = 'completed'
            self.db.execute('UPDATE state SET value=? WHERE key=?', (json.dumps(operations), 'sourceClears'))
        self.state = current
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

    def archive_for_reading_reset(self, source_id, request_id, current_source):
        self.lease.require_current()
        from core.source_clear import archive_for_reset

        with self.lock, self.db:
            self._clear_stream_update()
            current = archive_for_reset(self.state, source_id, current_source)
            operations = self.get('sourceClears')
            operations[request_id]['status'] = 'completed'
            self.db.executemany('UPDATE state SET value=? WHERE key=?', (
                (json.dumps(current, ensure_ascii=False), 'session'),
                (json.dumps(operations), 'sourceClears'),
            ))
        self.state = current

    def expire_logs(self):
        self.lease.require_current()
        """Only Host-owned diagnostics expire; history and receipts never do."""
        now = self.clock()
        with self.lock, self.db:
            self.db.execute('PRAGMA secure_delete=ON')
            for key, raw in self.db.execute("SELECT key, value FROM state WHERE key='session' OR key LIKE 'session:%' OR key LIKE 'execution:%'").fetchall():
                state = json.loads(raw)
                run = state.get('run')
                if not run or run['status'] in ('running', 'stopping', 'approval'):
                    continue
                terminal = run.get('terminalAt')
                if terminal is None:
                    # Legacy terminal runs have milliseconds in their progress receipt.
                    terminal = (run.get('progress') or {}).get('finishedAt')
                    run['terminalAt'] = terminal / 1000 if terminal is not None else now
                    terminal = run['terminalAt']
                if now >= terminal + 7 * 86400:
                    run['activity'] = []
                    run['approvals'] = []
                    run['error'] = None
                    run['logsExpired'] = True
                encoded = json.dumps(state, ensure_ascii=False)
                if encoded != raw:
                    self.db.execute('UPDATE state SET value=? WHERE key=?', (encoded, key))
                    if key == 'session':
                        self.state = state

    def runtime_cleanup(self):
        with self.lock:
            return list(self.machine_state.values())

    def close(self):
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.db.close()
