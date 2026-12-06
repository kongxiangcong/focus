"""Transient task registry. Only the caller's verified commit may persist a result."""
import logging
import os
import threading
import time
import uuid

from .answer_visual import derive_visual, VisualRejected
from .candidates import CandidateJSONError, CandidateTurns


class VisualTasks:
    def __init__(self, lock, backend_factory):
        self.enabled = os.environ.get('FOCUS_ANSWER_VISUALS', '1') == '1'
        self.lock = lock
        self.turns = CandidateTurns(backend_factory, guarded_factory=True)
        self.active = {}
        self.recent = []
        self.closed = False

    def report(self, reason, elapsed_ms, tokens):
        entry = dict(reason=reason, elapsedMs=elapsed_ms, extraTokens=tokens)
        self.recent.append(entry)
        self.recent[:] = self.recent[-256:]
        logging.getLogger(__name__).info('answer_visual %s', entry)
        return entry

    def start(self, key, inputs, publish, *, finished=None):
        """inputs() supplies derive_visual arguments. publish(record) runs under Host lock."""
        with self.lock:
            if not self.enabled or self.closed:
                return
            self.cancel(key)
            task_id = uuid.uuid4().hex
            cancelled = threading.Event()
            self.active[key] = (task_id, cancelled)
        started = time.monotonic()

        def run():
            reason = 'runtime'
            receipt = None
            def observed(tokens):
                with self.lock:
                    if receipt is not None:
                        receipt['extraTokens'] = tokens
                        logging.getLogger(__name__).info('answer_visual_cost task=%s tokens=%d', task_id, tokens)

            usage = {'observeTokens': observed}
            try:
                arguments = inputs()
                remaining = 30 - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError()
                record = derive_visual(self.turns, **arguments, task_id=task_id, cancelled=cancelled.is_set,
                                       timeout=remaining, usage=usage)
                with self.lock:
                    if self.active.get(key) != (task_id, cancelled) or not self.enabled or self.closed:
                        raise VisualRejected('scope')
                    if time.monotonic() - started >= 30:
                        raise TimeoutError()
                    publish(record)
                    reason = 'accepted' if record['blocks'] else 'empty'
            except VisualRejected as exc:
                reason = str(exc)
            except CandidateJSONError:
                reason = 'schema'
            except TimeoutError:
                reason = 'timeout'
            except Exception:
                reason = 'cancelled' if cancelled.is_set() else 'runtime'
            finally:
                with self.lock:
                    if self.active.get(key) == (task_id, cancelled):
                        self.active.pop(key)
                        if finished:
                            finished(reason)
                    receipt = self.report(reason, round((time.monotonic() - started) * 1000), usage.get('totalTokens'))
                    receipt['taskId'] = task_id

        threading.Thread(target=run, name='focus-answer-visual', daemon=True).start()
        return task_id

    def cancel(self, key):
        with self.lock:
            item = self.active.pop(key, None)
            if item:
                task_id, cancelled = item
                cancelled.set()
                self.turns.cancel(scope=task_id, immediate=True, background=True)

    def cancel_matching(self, predicate):
        with self.lock:
            for key in list(self.active):
                if predicate(key):
                    self.cancel(key)

    def close(self):
        with self.lock:
            self.closed = True
            self.turns.cancel(immediate=True, background=True)
            for key in list(self.active):
                self.cancel(key)
