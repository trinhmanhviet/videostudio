"""The three ChatGPT roles (scene planner, image director, motion director) as skills kept in this repository.

A skill is a folder under videostudio/skills/<name>/: SKILL.md (front matter with name, version, description and the
shared files it uses, then notes for people) plus the texts sent to ChatGPT, in requests/ (a whole request) and
references/ (a part inserted into a larger request). Shared texts live in skills/shared/ and are named in the front
matter ("shared: a, b").

Every video keeps a copy of the skills it uses (<video>/director-skills/<name>@<version>/ with snapshot.json listing
each file's sha256). The first time a video needs any skill, all skills are copied at once, so a video always asks
ChatGPT with one consistent set; when it resumes, or a corrected copy of it is made, it reads its own copy, never a
newer text from the repository. A copy whose files were changed or lost is replaced by the repository's skill and
noted in snapshot.json ("replaced"). When the video folder cannot hold a copy, the repository's skill is used.
Videos that were under way before the skills existed get the archived 1.0.0 copies (skills/archive/), the exact texts
they asked with before, so correcting a scene of an old video never rewrites all its H3 prompts and clips.
"""
import hashlib
import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

SKILLS_ROOT = Path(__file__).with_name('skills')
SNAPSHOT_FOLDER = 'director-skills'
MANIFEST = 'snapshot.json'
# Videos started before the skills existed (2026-12-08) asked with these texts; they keep asking with them.
LEGACY_VERSION = '1.0.0'
LEGACY_MARKERS = ('script.json', 'speech.json', 'images.json')


def _read(path):
    """A skill text as sent: universal newlines, without the file's final line breaks."""
    return Path(path).read_text(encoding='utf-8').rstrip('\n')


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _front_matter(text):
    lines = text.split('\n')
    if not lines or lines[0].strip() != '---':
        raise ValueError('SKILL.md must start with front matter')
    meta = {}
    for line in lines[1:]:
        if line.strip() == '---':
            return meta
        key, sep, value = line.partition(':')
        if sep:
            meta[key.strip()] = value.strip()
    raise ValueError('SKILL.md front matter is not closed')


@dataclass(frozen=True)
class Skill:
    name: str
    version: str
    description: str
    files: dict = field(repr=False)        # relative path ("references/x.md", "shared/y.md") -> text
    source: str = 'repo'                    # 'repo' or the snapshot folder it was read from

    def text(self, relative):
        """One file of the skill exactly as it is sent to ChatGPT."""
        try:
            return self.files[relative]
        except KeyError:
            raise KeyError(f'Skill {self.name} has no {relative}') from None

    def has(self, relative):
        return relative in self.files

    def role(self):
        """SKILL.md after its front matter: the role text a request includes with "@include SKILL.md"."""
        lines = self.files['SKILL.md'].split('\n')
        end = next(k for k, line in enumerate(lines[1:], 1) if line.strip() == '---')
        return '\n'.join(lines[end + 1:]).strip('\n')

    def request(self, relative, **values):
        """A request ready to send. Lines "@include <file>" become that file's text ("SKILL.md": the role text).
        Placeholders: <<name>> in templates that use them; a template without any (version 1.0.0) is a Python format
        string, kept so those videos ask exactly what they asked before."""
        lines = []
        for line in self.text(relative).split('\n'):
            name = line.strip()[len('@include '):].strip() if line.strip().startswith('@include ') else None
            lines.append(line if name is None else self.role() if name == 'SKILL.md' else self.text(name))
        text = '\n'.join(lines)
        if not re.search(r'<<\w+>>', text):
            return text.format(**values)
        # One pass, so a value that happens to contain "<<x>>" (scene data) is never filled in again.
        return re.sub(r'<<(\w+)>>', lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), text)

    def manifest(self):
        return {'name': self.name, 'version': self.version, 'files': {rel: _sha(text) for rel, text in sorted(self.files.items())}}


def names(root=None):
    root = Path(root or SKILLS_ROOT)
    return sorted(p.parent.name for p in root.glob('*/SKILL.md'))


def repo(name, root=None):
    """The skill as it is in the repository now."""
    root = Path(root or SKILLS_ROOT)
    folder = root / name
    meta = _front_matter(_read(folder / 'SKILL.md'))
    if meta.get('name') != name or not meta.get('version'):
        raise ValueError(f'{folder / "SKILL.md"}: front matter needs name: {name} and a version')
    files = {'SKILL.md': _read(folder / 'SKILL.md')}
    for part in ('requests', 'references'):
        for path in sorted((folder / part).glob('*.md')):
            files[f'{part}/{path.name}'] = _read(path)
    for shared in filter(None, (s.strip() for s in meta.get('shared', '').split(','))):
        files[f'shared/{shared}.md'] = _read(root / 'shared' / f'{shared}.md')
    return Skill(name, meta['version'], meta.get('description', ''), files)


def _load_copy(folder):
    """A video's copy of a skill, or None when it is missing or any file differs from its recorded sha256."""
    try:
        saved = json.loads((folder / MANIFEST).read_text(encoding='utf-8'))
        files = {rel: _read(folder / rel) for rel in saved['files']}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if any(_sha(text) != saved['files'][rel] for rel, text in files.items()):
        return None
    return Skill(saved['name'], saved['version'], saved.get('description', ''), files, source=str(folder))


def _write_copy(base, skill, note=None):
    folder = base / f'{skill.name}@{skill.version}'
    part = base / f'.{skill.name}@{skill.version}.part'
    shutil.rmtree(part, ignore_errors=True)
    for rel, text in skill.files.items():
        target = part / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + '\n', encoding='utf-8', newline='\n')
    manifest = dict(skill.manifest(), description=skill.description, copied=time.time(), **({'replaced': note} if note else {}))
    (part / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    if folder.exists():
        folder.rename(base / f'.{skill.name}@{skill.version}.replaced-{int(time.time() * 1000)}')
    part.rename(folder)
    return Skill(skill.name, skill.version, skill.description, skill.files, source=str(folder))


def _copies(base, name):
    return sorted(p for p in base.glob(f'{name}@*') if p.is_dir())


def archived(name, version=LEGACY_VERSION, root=None):
    """A version kept in skills/archive/<name>@<version>/ (a copy like a video's), or None."""
    return _load_copy(Path(root or SKILLS_ROOT) / 'archive' / f'{name}@{version}')


def _started_before_skills(output):
    return any((output / marker).is_file() for marker in LEGACY_MARKERS)


def for_job(job, name, root=None):
    """The skill this video uses: its own copy, made the first time it needs any skill. A video that was already
    under way before skills existed (it has a script) gets the archived 1.0.0 texts, which are exactly what it
    asked before; a new video gets the repository's current skills."""
    output = Path(job['output']) if job and job.get('output') else None
    if output is None or not output.is_dir():
        return repo(name, root)
    base = output / SNAPSHOT_FOLDER
    try:
        if not base.is_dir():
            legacy = _started_before_skills(output)
            base.mkdir()
            for other in names(root):
                _write_copy(base, (legacy and archived(other, root=root)) or repo(other, root))
        found = _copies(base, name)
        if len(found) == 1 and (skill := _load_copy(found[0])) is not None:
            return skill
        fresh = repo(name, root)
        note = 'copy changed or missing' if found else 'skill added after this video started'
        for old in found:
            if old.name != f'{fresh.name}@{fresh.version}':
                old.rename(base / f'.{old.name}.replaced-{int(time.time() * 1000)}')
        return _write_copy(base, fresh, note if found else None)
    except OSError:
        return repo(name, root)


def inherit(parent_output, child_output):
    """A video made from another one (corrected scenes, an edit plan) asks ChatGPT with the parent's skills."""
    source = Path(parent_output) / SNAPSHOT_FOLDER
    target = Path(child_output) / SNAPSHOT_FOLDER
    if not source.is_dir() or target.exists():
        return
    try:
        shutil.copytree(source, target, ignore=shutil.ignore_patterns('.*'))
    except OSError:
        shutil.rmtree(target, ignore_errors=True)   # the new video then copies the repository's skills itself
