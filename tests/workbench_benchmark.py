"""Measure the production Workbench on a disposable, offline copy under tmp/.
Run from the repository root. No inference, user identifiers or content in stdout.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from time import perf_counter

ROOT = Path.cwd()
sys.path[:0] = [str(ROOT), str(ROOT / '.agents')]
from host.workbench import Workbench
from host.server import Server


def sample(workspace, repeats, browser):
    def run(fn):
        t = perf_counter()
        result = fn()
        elapsed = round((perf_counter() - t) * 1000, 3)
        return result, elapsed

    state = json.loads((workspace / 'state.json').read_text(encoding='utf-8'))
    ids = list(state['sources'])
    with tempfile.TemporaryDirectory(dir=ROOT / 'tmp') as directory:
        settings = Path(directory) / 'settings.json'
        os.environ['FOCUS_SETTINGS_FILE'] = str(settings)
        wb, elapsed = run(lambda: Workbench(workspace=workspace, settings_path=settings))
        try:
            print(json.dumps({'open_ms': elapsed, 'sources': len(ids)}), flush=True)
            if browser:
                with Server(('127.0.0.1', 0), wb) as server:
                    worker = threading.Thread(target=server.serve_forever, daemon=True)
                    worker.start()
                    try:
                        subprocess.run(['node', str(Path(__file__).with_suffix('.cjs')),
                                        str(server.server_port), str(repeats)], check=True)
                    finally:
                        server.shutdown()
                        worker.join()
                return
            host = wb.host
            cases = {'snapshot_full': host._project_snapshot, 'library': host.library_sources,
                     'window': host.core.window, 'snapshot_cached': host.snapshot, 'event_cached': host.event_snapshot}
            for index, sid in enumerate(ids):
                cases[f'document_{index}'] = lambda sid=sid: host.source_document(sid)
            for name, fn in cases.items():
                first, cold = run(fn)
                data = json.dumps(first, sort_keys=True, ensure_ascii=False).encode()
                times = []
                for _ in range(repeats):
                    result, elapsed = run(fn)
                    if name.startswith('document_') or name == 'library':
                        assert result == first, f'Unstable output for {name}'
                    times.append(elapsed)
                row = {'case': name, 'first_ms': cold, 'samples_ms': times, 'bytes': len(data)}
                print(json.dumps(row), flush=True)
        finally:
            wb.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace-copy', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=7)
    parser.add_argument('--browser', action='store_true',
                        help='Measure /reading with Node Playwright and the current production build instead')
    args = parser.parse_args()
    path = args.workspace_copy.resolve()
    if not path.is_relative_to((ROOT / 'tmp').resolve()) or not (path / 'focus-workspace.json').is_file():
        parser.error('Use a disposable workspace copy under tmp/')
    if args.repeats < 1:
        parser.error('Use at least one repetition')
    sample(path, args.repeats, args.browser)
