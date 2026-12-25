"""Run with the project Python from the repo root. All sources are synthetic."""
import json
import shutil
from time import perf_counter
from unittest.mock import patch

from reading_fixture import ReadingFixture
from core.reading_workspace import WorkspaceCore
from core.source_library import LibraryOverviewIndex, SourceLibrary


def measure(fixture, count=36):
    workspace, source, _ = fixture._workspace()
    path = workspace / 'state.json'
    state = json.loads(path.read_text(encoding='utf-8'))
    for i in range(1, count):
        sid = f'scale-{i}-paper'
        target = source.parent / sid
        shutil.copytree(source, target)
        for name in ('source.yaml', 'reading/plans/plan-001/provenance.json'):
            file = target / name
            text = file.read_text(encoding='utf-8')
            file.write_text(text.replace(source.name, sid).replace('fixture:read', f'fixture:{i}'), encoding='utf-8')
        state['sources'][sid] = state['sources'][source.name].copy()
    path.write_text(json.dumps(state), encoding='utf-8')
    library = SourceLibrary(workspace)
    index = LibraryOverviewIndex()
    for case, repeats, rebuilds in [('full', 5, count), ('cold', 1, count), ('warm', 5, 0), ('edit', 5, 1)]:
        elapsed = []
        for i in range(repeats):
            if case == 'edit':
                record = source / 'reading/plans/plan-001/records/chunk-001.json'
                data = json.loads(record.read_text(encoding='utf-8'))
                data['translation'] = '译文' + '。' * i
                record.write_text(json.dumps(data), encoding='utf-8')
            with patch.object(WorkspaceCore, 'preparation_status', autospec=True,
                              side_effect=WorkspaceCore.preparation_status) as prepare:
                start = perf_counter()
                rows = library.overview(index=None if case == 'full' else index)
                elapsed.append(round((perf_counter() - start) * 1000, 2))
                assert prepare.call_count == rebuilds, (case, prepare.call_count)
            assert len(rows) == count and rows == library.overview()
        print(json.dumps(dict(case=case, sources=count, rebuilt=rebuilds, ms=elapsed)), flush=True)


if __name__ == '__main__':
    fixture = ReadingFixture()
    fixture.setUp()
    try:
        measure(fixture)
    finally:
        fixture.tearDown()
