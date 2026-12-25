import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from host.figure_recovery import FigureRecovery, candidates, recover
from host.core_bridge import bundle_fingerprint
from core.workspace_lifecycle import create_workspace, validate_workspace_data


class FigureRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bundle = self.root / 'parser-bundle'
        (self.bundle / 'images').mkdir(parents=True)
        (self.bundle / 'mineru').mkdir()
        self.paths = [f'images/image-{i:03}.jpg' for i in range(1, 4)]
        for path in self.paths:
            Image.new('RGB', (120, 80), 'blue').save(self.bundle / path)
        self.md = '\n\n'.join(f'![]({path})' for path in self.paths) + '\nFigure 13. Example'
        (self.bundle / 'content.md').write_text(self.md, encoding='utf8')
        self.entries = [dict(type='chart', page_idx=0, bbox=[x, 100, x+240, 260],
                             img_path=str(x)) for x in (90, 360, 630)]
        self.evidence = self.bundle / 'mineru/content_list.json'
        self.evidence.write_text(json.dumps(self.entries))
        pdf = PdfWriter()
        page = pdf.add_blank_page(width=500, height=500)
        stream = DecodedStreamObject()
        stream.set_data(b'0 0 1 rg 45 370 120 80 re f 180 370 120 80 re f 315 370 120 80 re f')
        page[NameObject('/Contents')] = pdf._add_object(stream)
        pdf.write(self.bundle / 'source.pdf')

    def test_single_group_two_renditions_and_no_rerender(self):
        result = recover(self.bundle, self.root / 'cache')
        self.assertEqual([g['members'] for g in result], [self.paths])
        self.assertEqual(result[0]['number'], '13')
        with Image.open(self.root / 'cache/0-small.jpg') as small, Image.open(self.root / 'cache/0-full.jpg') as full:
            self.assertLess(small.width, full.width)
        with patch('pypdfium2.PdfDocument', side_effect=AssertionError):
            self.assertEqual(recover(self.bundle, self.root / 'cache'), result)

    def test_background_enqueue_restart_and_asset_scope(self):
        workspace = self.root / 'kb'
        create_workspace(workspace)
        source = 'fixture-paper'
        root = workspace / 'sources' / source
        original = bundle_fingerprint(self.bundle)
        ready = threading.Event()
        worker = FigureRecovery(workspace, ready.set)
        worker.start()
        try:
            root.mkdir(parents=True)
            self.bundle.rename(root / 'parser-bundle')
            worker.enqueue(source)
            self.assertTrue(ready.wait(10))
            self.assertEqual(bundle_fingerprint(root / 'parser-bundle'), original)
            self.assertTrue(worker.read(source, original, '0-full.jpg').startswith(bytes.fromhex('ffd8')))
            for version, path in [(original, '../source.pdf'), ('0'*64, '0-small.jpg'), (original, '2-full.jpg')]:
                with self.assertRaises(ValueError):
                    worker.read(source, version, path)
        finally:
            worker.close()
        validate_workspace_data(workspace)
        ready.clear()
        with patch('pypdfium2.PdfDocument', side_effect=AssertionError):
            worker = FigureRecovery(workspace, ready.set)
            worker.start()
            try:
                self.assertTrue(ready.wait(5))
            finally:
                worker.close()

    def test_unverified_and_blank_regions_fall_back(self):
        pdf = PdfWriter()
        pdf.add_blank_page(width=500, height=500)
        pdf.write(self.bundle / 'source.pdf')
        self.assertEqual(recover(self.bundle, self.root / 'cache'), [])

    def test_different_pages_and_prose_are_boundaries(self):
        self.entries[0]['page_idx'] = 1
        self.evidence.write_text(json.dumps(self.entries))
        self.assertEqual(recover(self.bundle, self.root / 'cache'), [])
        self.assertEqual(list(candidates(self.md.replace('\nFigure', '\nBody text.\nFigure'))), [])
        self.assertEqual(list(candidates(self.md.replace('Figure', 'Table'))), [])
