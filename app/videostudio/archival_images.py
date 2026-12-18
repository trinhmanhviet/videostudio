"""Automatic real-world archival/reference image discovery via Wikipedia & Wikimedia Commons.

For factual/documentary jobs (`research` / `provided_narration`) that do not already carry
a manually attached `reference_pool`, discovers relevant historical/real photos from
Wikipedia/Wikimedia Commons, downloads them politely into an `image_pool` with
`usage='direct'`, and caches the pool ID in the job output folder so resume is idempotent.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import image_pool

USER_AGENT = 'VideoStudioArchival/1.0 (https://videostudio.multigen.store)'
SKIP_EXTS = ('.svg', '.gif', '.ogv', '.webm', '.pdf', '.tif', '.tiff', '.webp')
SKIP_NAME_RE = re.compile(
    r'(?:icon|logo|flag_of|coat_of_arms|commons-logo|wiki|ambox|question_book|edit-clear|padlock|symbol|diagram_blank|locator_map|blank_map)',
    re.I,
)
MIN_WIDTH = 420
MAX_ARCHIVAL_IMAGES = 8

TOPIC_PROMPT = """Bạn đang tìm ảnh tư liệu thật trên Wikipedia tiếng Anh cho một video tài liệu/vụ án/bí ẩn.
Hãy trích xuất tối đa 5 tên bài Wikipedia tiếng Anh (hoặc cụm từ khóa tiếng Anh chính xác) tương ứng với các sự kiện, địa điểm, phương tiện, nhân vật, hiện vật hoặc hiện tượng khoa học CÓ THẬT được nhắc trong kịch bản bên dưới.
Ví dụ: nếu bài nói về tàu Star Dust cải tạo từ máy bay Lancaster của Anh rơi trên dãy Andes -> ["1947 BSAA Avro Lancastrian Star Dust accident", "Avro Lancaster", "Tupungato"].
Nếu kịch bản hoàn toàn hư cấu/không có đối tượng có thật ngoài đời -> trả về mảng rỗng [].

Tiêu đề: {project}
Kịch bản:
{script}

Trả về đúng một đối tượng JSON: {{"topics": ["...", "..."]}}."""


def _http_get_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _http_download(url: str, timeout: int = 30, retries: int = 2) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception:
            if attempt >= retries:
                raise
            time.sleep(2.5 * (attempt + 1))
    raise RuntimeError('Download failed')


def extract_topics(project: str, script_text: str, ask_chatgpt=None) -> list[str]:
    """Return up to 5 English Wikipedia topics for the script."""
    if ask_chatgpt is not None:
        try:
            prompt = TOPIC_PROMPT.format(
                project=(project or '')[:200],
                script=(script_text or '')[:3500],
            )
            answer = ask_chatgpt(prompt)
            raw = answer.get('topics') if isinstance(answer, dict) else None
            if isinstance(raw, list):
                cleaned = [str(t).strip() for t in raw if isinstance(t, str) and str(t).strip()]
                if cleaned:
                    return list(dict.fromkeys(cleaned))[:5]
        except Exception:
            pass
    # Deterministic fallback: extract capitalized phrases / project title
    candidates: list[str] = []
    if project and project.strip():
        candidates.append(project.strip())
    for match in re.findall(r'\b[A-Z][A-Za-z0-9\-]{2,}(?:\s+[A-Z][A-Za-z0-9\-]{2,}){0,3}\b', script_text or ''):
        if match not in candidates:
            candidates.append(match)
    return candidates[:5]


def _resolve_wiki_title(query: str, http_json=_http_get_json) -> str | None:
    url = 'https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode({
        'action': 'query',
        'list': 'search',
        'srsearch': query,
        'srlimit': 1,
        'format': 'json',
    })
    data = http_json(url)
    hits = (data.get('query') or {}).get('search') or []
    return hits[0]['title'] if hits else None


def _wiki_article_images(title: str, http_json=_http_get_json) -> list[dict]:
    url = 'https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode({
        'action': 'query',
        'titles': title,
        'prop': 'images',
        'imlimit': 25,
        'format': 'json',
    })
    data = http_json(url)
    pages = (data.get('query') or {}).get('pages') or {}
    titles: list[str] = []
    for page in pages.values():
        for img in page.get('images') or []:
            name = str(img.get('title') or '')
            low = name.lower()
            if not name or any(low.endswith(ext) for ext in SKIP_EXTS) or SKIP_NAME_RE.search(name):
                continue
            titles.append(name)
    if not titles:
        return []
    url2 = 'https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode({
        'action': 'query',
        'titles': '|'.join(titles[:15]),
        'prop': 'imageinfo',
        'iiprop': 'url|size|mime',
        'format': 'json',
    })
    data2 = http_json(url2)
    results: list[dict] = []
    for page in ((data2.get('query') or {}).get('pages') or {}).values():
        ii = (page.get('imageinfo') or [{}])[0]
        mime = str(ii.get('mime') or '')
        w, h = int(ii.get('width') or 0), int(ii.get('height') or 0)
        img_url = str(ii.get('url') or '').split('?')[0]
        if not mime.startswith('image/') or w < MIN_WIDTH or h < image_pool.MIN_SIDE:
            continue
        if w / max(1, h) > 4 or h / max(1, w) > 4:
            continue
        label = re.sub(r'^File:', '', str(page.get('title') or '')).rsplit('.', 1)[0].replace('_', ' ')
        results.append({
            'url': img_url,
            'description': f'Ảnh tư liệu ({title}): {label}',
            'width': w,
            'height': h,
        })
    return results


def fetch_archival_candidates(topics: list[str], limit: int = MAX_ARCHIVAL_IMAGES, http_json=_http_get_json) -> list[dict]:
    """Collect diverse archival image candidates across topics without duplicates."""
    by_topic: list[list[dict]] = []
    seen_urls: set[str] = set()
    for topic in topics:
        try:
            resolved = _resolve_wiki_title(topic, http_json=http_json)
            if not resolved:
                continue
            imgs = _wiki_article_images(resolved, http_json=http_json)
            unique = []
            for item in imgs:
                if item['url'] not in seen_urls:
                    seen_urls.add(item['url'])
                    unique.append(item)
            if unique:
                by_topic.append(unique)
        except Exception:
            continue
    # Interleave across topics so every subject gets represented before taking extras from one article
    picked: list[dict] = []
    idx = 0
    while len(picked) < limit:
        added_any = False
        for group in by_topic:
            if idx < len(group) and len(picked) < limit:
                picked.append(group[idx])
                added_any = True
        if not added_any:
            break
        idx += 1
    return picked


def ensure_archival_pool(
    job: dict,
    scenes_items: list[dict],
    ask_chatgpt=None,
    root: Path | None = None,
    http_json=_http_get_json,
    downloader=_http_download,
    delay_seconds: float = 1.2,
) -> str | None:
    """Discover and cache archival images for a factual/documentary job; returns pool_id or None."""
    req = job.get('request') or {}
    if req.get('reference_pool'):
        return req['reference_pool']
    if req.get('workflow_mode') not in ('research', 'provided_narration') or req.get('content_style') == 'meme':
        return None
    cache_path = Path(job['output']) / 'auto-archival-pool.json'
    if cache_path.is_file():
        try:
            saved = json.loads(cache_path.read_text(encoding='utf-8'))
            pid = saved.get('pool_id')
            if pid and image_pool.load_pool(pid, root=root):
                return pid
            if saved.get('empty'):
                return None
        except (OSError, ValueError):
            pass

    project = str(req.get('project') or '')
    narration = '\n'.join(str(s.get('narration') or s.get('text') or '') for s in scenes_items)
    topics = extract_topics(project, narration, ask_chatgpt=ask_chatgpt)
    if not topics:
        cache_path.write_text(json.dumps({'empty': True, 'topics': []}, ensure_ascii=False), encoding='utf-8')
        return None

    candidates = fetch_archival_candidates(topics, limit=MAX_ARCHIVAL_IMAGES, http_json=http_json)
    if not candidates:
        cache_path.write_text(json.dumps({'empty': True, 'topics': topics}, ensure_ascii=False), encoding='utf-8')
        return None

    pool_id = hashlib.sha256(f"auto-archival:{job.get('id')}:{','.join(topics)}".encode('utf-8')).hexdigest()[:32]
    entries = []
    for num, cand in enumerate(candidates, 1):
        if num > 1 and delay_seconds > 0:
            time.sleep(delay_seconds)
        try:
            raw = downloader(cand['url'])
            entry = image_pool.add_picture(
                pool_id, raw, cand['description'], cand['url'], 'ref', num, root=root, usage='direct'
            )
            if entry:
                entries.append(entry)
        except Exception:
            continue

    if not entries:
        cache_path.write_text(json.dumps({'empty': True, 'topics': topics}, ensure_ascii=False), encoding='utf-8')
        return None

    image_pool.save_pool(pool_id, entries, root=root)
    tmp = cache_path.with_suffix('.part')
    tmp.write_text(json.dumps({'pool_id': pool_id, 'topics': topics, 'count': len(entries)}, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(cache_path)
    return pool_id
