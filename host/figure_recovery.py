"""Derived PDF figures. Never modify a Parser Bundle or its text offsets."""
import json
import logging
import queue
import re
import threading
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageChops, ImageStat

_IMAGE = re.compile(r'!\[[^\]]*\]\((images/image-\d+\.(?:jpg|jpeg|png|webp))\)', re.I)
_CAPTION = re.compile(r'^(?:Figure|Fig\.?|图)\s*(\d+[a-z]?)\s*[.:：|。]', re.I)
_PDF_LOCK = threading.Lock()  # PDFium is process-wide, including across Workspaces.


def candidates(markdown):
    pending = []
    for line in markdown.splitlines():
        line = re.sub(r'</?sup>', '', line.strip())
        if not line:
            continue
        if match := _IMAGE.fullmatch(line):
            pending.append(match[1])
            continue
        if match := _CAPTION.match(line):
            if 2 <= len(pending) <= 36 and len(set(pending)) == len(pending):
                yield dict(number=match[1], caption=line[:600], members=pending)
        elif re.match(r'^\([a-z]\)\s', line, re.I) or (pending and len(line) < 60 and '(' in line and line.endswith(')')):
            continue
        pending = []


def _layout(bundle, markdown):
    path = bundle / 'mineru/content_list.json'
    if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        return None
    records = json.loads(path.read_text(encoding='utf8'))
    panels = [r for r in records if r.get('type') in ('chart', 'image') and r.get('img_path')]
    names = _IMAGE.findall(markdown)
    if len(names) != len(panels) or len(set(names)) != len(names):
        return {}
    return dict(zip(names, panels))


def _from_layout(layout, members, doc, bundle):
    rows = [layout[name] for name in members]
    pages = {r['page_idx'] for r in rows}
    if len(pages) != 1 or type(rows[0]['page_idx']) is not int or not 0 <= rows[0]['page_idx'] < len(doc):
        return None
    page = rows[0]['page_idx']
    width, height = doc.get_page_size(page)
    boxes = []
    for row, name in zip(rows, members):
        x, y, r, b = row['bbox']
        if not (0 <= x < r <= 1000 and 0 <= y < b <= 1000):
            return None
        with Image.open(bundle / name) as im:
            ratio = (r-x)*width*im.height / ((b-y)*height*im.width)
            if not .84 <= ratio <= 1.18:
                return None
        boxes.append((x*width/1000, y*height/1000, r*width/1000, b*height/1000))
    return page, boxes


def _render(page, rect, scale):
    w, h = page.get_size()
    x, y, r, b = rect
    with closing(page.render(scale=scale, crop=(x, h-b, w-r, y))) as bitmap:
        return bitmap.to_pil().convert('RGB').copy()


def _locate(scan, panel):
    """Legacy MinerU crops use 200 dpi. Match them in the caption strip at low resolution."""
    w, h = round(panel.width * .36 * 72/200), round(panel.height * .36 * 72/200)
    dx, dy = scan.width-w+1, scan.height-h+1
    if min(w, h) < 10 or min(dx, dy) < 1:
        return None
    target = panel.convert('L').resize((w, h))
    # Accumulate a sparse absolute-difference map using Pillow's native pixel operations.
    step = max(1, int((w*h/160)**.5))
    points = [(target.getpixel((i, j)), i, j) for i in range(0, w, step) for j in range(0, h, step)]
    if ImageStat.Stat(target).stddev[0] < 8:
        return None
    score = Image.new('L', (dx, dy))
    for v, i, j in sorted(points)[:128]:
        offset = scan.crop((i, j, i+dx, j+dy))
        score = ImageChops.add(score, offset.point([min(4, abs(k-v)//18) for k in range(256)]))
    raw = score.tobytes()
    j, i = divmod(raw.index(min(raw)), dx)
    crop = scan.crop((i, j, i+w, j+h))
    error = ImageStat.Stat(ImageChops.difference(crop, target)).rms[0]
    if error > ImageStat.Stat(target).stddev[0] * .85:
        return None
    return i, j, i+w, j+h


def _caption_positions(doc, groups, layout, stopped):
    numbers = {g['number'] for g in groups}
    positions = {}
    if layout is None:
        pages = range(min(len(doc), 200))
    else:
        pages = sorted({layout[name]['page_idx'] for g in groups for name in g['members']
                        if name in layout and type(layout[name].get('page_idx')) is int
                        and 0 <= layout[name]['page_idx'] < len(doc)})
    for index in pages:
        if stopped():
            break
        with closing(doc[index]) as page, closing(page.get_textpage()) as text:
            for match in re.finditer(r'(?im)^(?:Figure|Fig\.?|图)\s*(\d+[a-z]?)\s*[.:：|。]', text.get_text_bounded()):
                if match[1] not in numbers:
                    continue
                with closing(text.search(match[0])) as search:
                    hit = search.get_next()
                    if hit and not search.get_next():
                        top = page.get_height() - text.get_charbox(hit[0])[3]
                        positions.setdefault(match[1], []).append((index, top))
    return positions


def _legacy(doc, positions, group, bundle):
    hits = positions.get(group['number'], [])
    if len(hits) != 1:
        return None
    index, bottom = hits[0]
    with closing(doc[index]) as page:
        width, height = page.get_size()
        if not (0 < bottom <= height <= 2000 and 0 < width <= 1500):
            return None
        top = max(0, bottom - 600)
        scan = _render(page, (0, top, width, bottom), 1.44).convert('L')
        scan = scan.resize((round(width*.36), round((bottom-top)*.36)))
    boxes = []
    for name in group['members']:
        with Image.open(bundle / name) as image:
            box = _locate(scan, image)
        if not box:
            return None
        x, y, r, b = box
        boxes.append((x/.36, top+y/.36, r/.36, top+b/.36))
    if bottom - max(b[3] for b in boxes) > 45:
        return None
    return index, boxes


def _bounds(boxes, width, height):
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    r, b = max(t[2] for t in boxes), max(t[3] for t in boxes)
    if sum((c-a)*(d-e) for a, e, c, d in boxes) < .48*(r-x)*(b-y):
        return None
    for i, (left, top, right, bottom) in enumerate(boxes):
        for a, e, c, d in boxes[:i]:
            if min(c, right)-max(a, left) > 8 and min(d, bottom)-max(e, top) > 8:
                return None
    return max(0, x-5), max(0, y-17), min(width, r+5), min(height, b+3)


def _trim_margin(image, scale):
    # Snap the extra top margin to whitespace, avoiding a sliced preceding text line.
    strip = image.crop((0, 0, image.width, min(image.height, round(17*scale)))).convert('L')
    blank = [i for i in range(strip.height) if strip.crop((0, i, strip.width, i+1)).getextrema()[0] > 228]
    if blank:
        return image.crop((0, blank[0], image.width, image.height))
    return image


def recover(bundle: Path, cache: Path, stopped=lambda: False):
    manifest = cache / 'groups.cache'
    markdown = (bundle / 'content.md').read_text(encoding='utf8')
    groups = list(candidates(markdown))
    if manifest.is_file():
        try:
            saved = json.loads(manifest.read_text(encoding='utf8'))
            if (isinstance(saved, list) and len(saved) <= len(groups) and all(g in groups for g in saved)
                    and all((cache / f'{i}-{size}.jpg').is_file() for i in range(len(saved)) for size in ('small', 'full'))):
                return saved
        except ValueError:
            pass
    if not groups:
        return []
    layout = _layout(bundle, markdown)
    import pypdfium2 as pdf
    result = []
    with _PDF_LOCK, closing(pdf.PdfDocument(bundle / 'source.pdf')) as doc:
        positions = _caption_positions(doc, groups, layout, stopped)
        for group in groups:
            if stopped():
                return []
            try:
                found = (_legacy(doc, positions, group, bundle) if layout is None else
                         _from_layout(layout, group['members'], doc, bundle))
                if not found or stopped():
                    continue
                index, boxes = found
                with closing(doc[index]) as page:
                    width, height = page.get_size()
                    rect = _bounds(boxes, width, height)
                    if not rect or max(width, height) > 3000 or page.get_rotation():
                        continue
                    x, y, r, b = rect
                    for p, top in positions.get(group['number'], []):
                        if p == index and 0 < top-b < 26:
                            b = top - 1
                    scale = min(4, 2800/max(r-x, b-y))
                    image = _trim_margin(_render(page, (x, y, r, b), scale), scale)
                    dark, light = image.convert('L').getextrema()
                    if light - dark < 12:
                        continue
                cache.mkdir(exist_ok=True)
                image.save(cache / f'{len(result)}-full.jpg', quality=94, subsampling=0)
                image.thumbnail((960, 960), Image.Resampling.LANCZOS)
                image.save(cache / f'{len(result)}-small.jpg', quality=87)
                result.append(group)
            except (KeyError, ValueError, TypeError, IndexError, FileNotFoundError, pdf.PdfiumError):
                continue
    cache.mkdir(exist_ok=True)
    temp = cache / 'groups.tmp'
    temp.write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
    temp.replace(manifest)
    return result


class FigureRecovery:
    """One background worker per host. Reader projections only consult the ready map."""

    def __init__(self, workspace, notify):
        self.sources = workspace / 'sources'
        self.notify = notify
        self.groups = {}
        self.pending = queue.SimpleQueue()
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._run, name='focus-figures', daemon=True)

    def start(self):
        self.worker.start()

    def enqueue(self, source):
        if source.endswith('-paper'):
            self.pending.put(source)

    def close(self):
        self.stop.set()
        self.pending.put(None)
        self.worker.join()

    def _root(self, source):
        from core.reading_workspace import validate_source_id
        root = self.sources / validate_source_id(source)
        if root.resolve() != root or not root.is_dir():
            raise ValueError('Invalid figure source')
        return root

    def _run(self):
        for root in self.sources.glob('*-paper'):
            if not root.name.startswith('.') and not self.stop.is_set():
                self.enqueue(root.name)
        while not self.stop.is_set():
            source = self.pending.get()
            if source is None:
                return
            try:
                root = self._root(source)
                for bundle in [root / 'parser-bundle', *(root / 'reading/bundles').glob('*')]:
                    if self.stop.is_set():
                        return
                    if (bundle / 'source.pdf').is_file():
                        self._prepare(root, bundle)
            except Exception:
                logging.getLogger(__name__).warning('PDF figure recovery skipped', exc_info=True)

    def _prepare(self, root, bundle):
        from core.source_provenance import bundle_fingerprint
        if bundle.resolve() != bundle or any(p.resolve() != p for p in (
                bundle / 'source.pdf', bundle / 'content.md', bundle / 'images', bundle / 'mineru/content_list.json')):
            return
        if any(p.is_symlink() for p in (bundle / 'images').glob('*')):
            return
        if not any(candidates((bundle / 'content.md').read_text(encoding='utf8'))):
            return
        version = bundle_fingerprint(bundle)
        key = (root.name, version)
        if key in self.groups:
            return
        cache = root / ('.figures-v1-' + version)
        if cache.resolve() != cache or any(p.resolve() != p for p in cache.glob('*')):
            return
        groups = recover(bundle, cache, self.stop.is_set)
        if self.stop.is_set() or not groups:
            return
        base = '/reader/figures/' + quote(root.name, safe='') + '/' + version + '/'
        self.groups[key] = [
            dict(number=g['number'], members=g['members'], caption=g['caption'],
                 preview=base + f'{i}-small.jpg', full=base + f'{i}-full.jpg')
            for i, g in enumerate(groups)]
        self.notify()

    def read(self, source, version, filename):
        match = re.fullmatch(r'(\d{1,5})-(small|full)\.jpg', filename)
        groups = self.groups.get((source, version), ())
        if not match or int(match[1]) >= len(groups) or str(int(match[1])) != match[1]:
            raise ValueError('Unknown figure')
        target = self._root(source) / ('.figures-v1-' + version) / filename
        if target.resolve() != target:
            raise ValueError('Invalid figure path')
        return target.read_bytes()
