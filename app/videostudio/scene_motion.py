"""Tạo lại video một cảnh: the owner remakes the H3 clip of one scene from the video's scene page and watches it there
before approving (owner, 2026-11-30: "phải xem được thì mới duyệt được chứ").

A task is queued in scene_motion_tasks and run by the same background worker loop, under the same worker lock, as the
scene-image tasks and the video jobs, so the GPU never does two things at once. The clip is made by motion_clips.attach
for that one scene, from the scene as "Xuất video mới" will see it (the picture chosen in the scene editor, the
parent's seeds, the owner's prompt and retake number), and lands in the video's motion folder with its receipt; the
export copies that folder, so the new video reuses exactly the clip the owner watched."""
import json
import threading
import time
import uuid
from pathlib import Path

from .core import Cancelled

PENDING = ('queued', 'running')


class SceneMotionJobs:
    def __init__(self, store, editor=None, pipeline=None):
        from .scene_editor import SceneEditor
        self.store, self.editor, self.pipeline = store, editor or SceneEditor(store), pipeline
        with store.db() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS scene_motion_tasks(id TEXT PRIMARY KEY, job TEXT NOT NULL, scene_index INTEGER NOT NULL,
                prompt TEXT, attempt INTEGER NOT NULL, state TEXT NOT NULL, error TEXT, created REAL NOT NULL, updated REAL NOT NULL)''')
            columns={r[1] for r in c.execute('PRAGMA table_info(scene_motion_tasks)')}
            if 'source_image_sha256' not in columns:c.execute('ALTER TABLE scene_motion_tasks ADD COLUMN source_image_sha256 TEXT')
            if 'editor_version' not in columns:c.execute('ALTER TABLE scene_motion_tasks ADD COLUMN editor_version INTEGER')

    # --- requests -----------------------------------------------------------------------------------------
    def start(self, jid, index, prompt=None, expected_image_sha256=None, editor_version=None):
        from .motion_clips import request_retake
        job = self.store.get(jid)
        if job['request'].get('motion_mode') != 'h3':
            raise ValueError('Video này không dùng chuyển động thật')
        view = self.editor.view(jid)
        scenes = view['scenes']
        if type(index) is not int or not 0 <= index < len(scenes):
            raise ValueError('Không có cảnh này')
        if job['state'] in ('queued', 'running', 'retrying'):
            raise ValueError('Video đang chạy; chờ xong rồi tạo lại clip từng cảnh.')
        from .core import digest
        source=scenes[index]
        if expected_image_sha256 is not None and source['image_sha256']!=expected_image_sha256:
            raise ValueError('Ảnh nguồn đã thay đổi; đọc lại cảnh trước khi tạo clip')
        if digest(source['image_path'])!=source['image_sha256']:raise ValueError('File ảnh nguồn đã đổi')
        with self.store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            self.editor._mutable(c,jid,view['version'] if editor_version is None else editor_version)
            if c.execute(f'SELECT 1 FROM scene_motion_tasks WHERE job=? AND scene_index=? AND state IN ({",".join("?" * len(PENDING))})',
                         (jid, index, *PENDING)).fetchone():
                raise ValueError('Cảnh này đang được làm clip; chờ xong đã.')
            entry = request_retake(Path(job['output']) / 'motion', index, prompt)
            identifier, now = uuid.uuid4().hex, time.time()
            c.execute('INSERT INTO scene_motion_tasks(id,job,scene_index,prompt,attempt,state,error,created,updated,source_image_sha256,editor_version) VALUES(?,?,?,?,?,?,NULL,?,?,?,?)',
                      (identifier, jid, index, entry['prompt'], entry['attempt'], 'queued', now, now,source['image_sha256'],view['version']))
            self.store.event(c, jid, 'render', 'motion_retake_queued', f'Cảnh {index + 1}: làm lại clip H3 (lần {entry["attempt"]})')
        return self.get(identifier)

    def get(self, identifier):
        with self.store.db() as c:
            row = c.execute('SELECT * FROM scene_motion_tasks WHERE id=?', (identifier,)).fetchone()
        if not row:
            raise KeyError(identifier)
        return dict(row)

    def latest(self, jid):
        """The newest task of each scene of a video: {index: {'state', 'error', 'attempt', 'updated'}}."""
        with self.store.db() as c:
            rows = c.execute('SELECT * FROM scene_motion_tasks WHERE job=? ORDER BY created', (jid,)).fetchall()
        return {row['scene_index']: {'state': row['state'], 'error': row['error'], 'attempt': row['attempt'], 'updated': row['updated']}
                for row in rows}

    # --- worker -------------------------------------------------------------------------------------------
    def step(self, owner):
        """Run one queued clip under the shared worker lock (api.loop); False when there is nothing to do."""
        if not self.store.lock(owner):
            return False
        try:
            with self.store.db() as c:
                c.execute('BEGIN IMMEDIATE')
                row = c.execute("SELECT id FROM scene_motion_tasks WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
                if not row:
                    return False
                identifier = row['id']
                c.execute("UPDATE scene_motion_tasks SET state='running',error=NULL,updated=? WHERE id=?", (time.time(), identifier))
            task = self.get(identifier)
            try:
                self.run(task)
                self._finish(identifier, 'completed', None)
            except Cancelled:
                self._finish(identifier, 'cancelled', 'Đã dừng.')
            except Exception as error:
                self._finish(identifier, 'failed', str(error)[:1200])
            return True
        finally:
            self.store.release(owner)

    def _finish(self, identifier, state, error):
        with self.store.db() as c:
            c.execute('UPDATE scene_motion_tasks SET state=?,error=?,updated=? WHERE id=?', (state, error, time.time(), identifier))

    def run(self, task):
        """Make the clip of one scene exactly as the next export would see that scene."""
        from . import media, motion_clips
        if self.pipeline is None:
            raise RuntimeError('Chưa nối với bộ làm video')
        job = self.store.get(task['job'])
        provider = job['checkpoints']['images'].get('image_provider', job['request'].get('image_provider'))
        # Same scene list as scene_editor.export gives the new video (then media.render_scenes).
        selected=self.editor.view(task['job'])['scenes']
        from .core import digest
        source=selected[task['scene_index']]
        if task.get('source_image_sha256') and (source['image_sha256']!=task['source_image_sha256'] or digest(source['image_path'])!=task['source_image_sha256']):
            raise ValueError('Ảnh nguồn đã đổi sau khi xếp clip; hãy tạo lại từ cảnh mới')
        scenes = [{'path': r['image_path'], 'duration': r['duration'], 'scene_id': r['scene_id'],
                   'image_provider': r.get('image_provider')} for r in selected]
        scenes = [{**s, 'image_provider': s.get('image_provider', provider)} for s in scenes]
        wide = media.scenes_are_wide(scenes)
        logs = []
        context = getattr(self.pipeline, 'context', None)
        if context is not None:
            context.job, context.text_provider = job['id'], job['request'].get('text_provider', 'chatgpt')

        def check():
            if self.get(task['id'])['state'] != 'running':
                raise Cancelled()
        try:
            out = self.pipeline._with_comfy_hold(job, 'render', lambda j, chk: motion_clips.attach(
                self.pipeline, j, scenes, wide, chk, only=task['scene_index'], on_log=logs.append), check)
        finally:
            if context is not None:
                context.job = None
        if not out[task['scene_index']].get('motion_clip'):
            problem = next((line for line in reversed(logs) if 'chưa' in line or 'thiếu' in line or 'lỗi' in line), None)
            raise RuntimeError(problem or 'H3 chưa làm được clip cảnh này.')
