import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const scriptUrl = new URL('../static/assistant-workspace.js', import.meta.url);

function loadModule() {
  assert.equal(fs.existsSync(scriptUrl), true, 'assistant-workspace.js must exist');
  let seq = 0;
  const ctx = vm.createContext({
    URL,
    URLSearchParams,
    console,
    crypto: { randomUUID: () => `turn-uuid-${++seq}` },
  });
  vm.runInContext(fs.readFileSync(scriptUrl, 'utf8'), ctx);
  return ctx.AssistantWorkspace;
}

function makeFakeDoc() {
  function makeEl(tag) {
    return {
      tagName: tag.toUpperCase(),
      className: '',
      textContent: '',
      attributes: {},
      children: [],
      setAttribute(k, v) { this.attributes[k] = String(v); },
      append(...nodes) {
        for (const n of nodes) {
          if (n == null) continue;
          this.children.push(typeof n === 'string' ? { tagName: '#TEXT', textContent: n } : n);
        }
      },
    };
  }
  return {
    createElement: makeEl,
    createTextNode: (t) => ({ tagName: '#TEXT', textContent: String(t) }),
  };
}

function collectTags(node, out = []) {
  if (!node) return out;
  out.push(node);
  for (const ch of node.children || []) collectTags(ch, out);
  return out;
}

test('mobile Enter and IME composition do not accidentally submit a paid AI turn', () => {
  const aw = loadModule();
  assert.equal(aw.shouldSendOnEnter({key:'Enter'}, true), false);
  assert.equal(aw.shouldSendOnEnter({key:'Enter',isComposing:true}, false), false);
  assert.equal(aw.shouldSendOnEnter({key:'Enter',shiftKey:true}, false), false);
  assert.equal(aw.shouldSendOnEnter({key:'Enter'}, false), true);
});

test('streaming follows the bottom without interrupting someone reading earlier messages', () => {
  const aw = loadModule();
  assert.equal(aw.shouldFollowMessages(600,400,1000),true);
  assert.equal(aw.shouldFollowMessages(590,400,1000),true);
  assert.equal(aw.shouldFollowMessages(100,400,1000),false);
});

test('extracts valid artifact://<id> tokens and rejects unsafe characters', () => {
  const aw = loadModule();
  const md = [
    'Phân tích cảnh 21:',
    '![Ảnh cảnh 21](artifact://art_IMG-21_ok)',
    '[Phát clip H3 cảnh 21](artifact://art_VID-21_ok)',
    '![Bad](artifact://../../etc/passwd)',
    '[XSS](javascript:alert(1))',
  ].join('\n');
  const tokens = aw.parseArtifactTokens(md);
  assert.equal(tokens.length, 2);
  assert.equal(tokens[0].id, 'art_IMG-21_ok');
  assert.equal(tokens[0].isImageSyntax, true);
  assert.equal(tokens[1].id, 'art_VID-21_ok');
  assert.equal(tokens[1].isImageSyntax, false);
});

test('renderSafeMarkdown blocks HTML XSS and renders <=250KB thumb img + 206 raw video player', () => {
  const aw = loadModule();
  const doc = makeFakeDoc();
  const root = aw.renderSafeMarkdown(
    doc,
    '<script>alert(1)</script>\n![Ảnh cảnh 21](artifact://img_abc123)\n[Phát clip H3](artifact://vid_xyz789)',
    [{ artifact_id: 'vid_xyz789', kind: 'motion_clip', label: 'Clip H3' }]
  );
  const all = collectTags(root);
  assert.equal(all.some((n) => n.tagName === 'SCRIPT'), false);
  const imgs = all.filter((n) => n.tagName === 'IMG');
  assert.equal(imgs.length, 1);
  assert.equal(imgs[0].src, '/api/assistant/media/img_abc123?variant=thumb');
  const vids = all.filter((n) => n.tagName === 'VIDEO');
  assert.equal(vids.length, 1);
  assert.equal(vids[0].src, '/api/assistant/media/vid_xyz789?variant=raw');
});

test('turnKeyFor reuses idempotent client_turn_id for identical pending message and rotates on change', () => {
  const aw = loadModule();
  const map = new Map();
  const storage = { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) };
  const k1 = aw.turnKeyFor(storage, 'conv-1', 'Sửa cảnh 21', { job_id: 'j1', scene_index: 21 });
  const k2 = aw.turnKeyFor(storage, 'conv-1', 'Sửa cảnh 21', { job_id: 'j1', scene_index: 21 });
  assert.equal(k1, k2);
  const k3 = aw.turnKeyFor(storage, 'conv-1', 'Sửa cảnh 29', { job_id: 'j1', scene_index: 29 });
  assert.notEqual(k1, k3);
});

test('mergeContextArtifacts retains initial scene media alongside new candidate images and labels queued clearly', () => {
  const aw = loadModule();
  const merged = aw.mergeContextArtifacts(
    [{ artifact_id: 'orig_111', kind: 'scene_image', label: 'Ảnh cảnh 21' }],
    [
      { artifact_id: 'orig_111', kind: 'scene_image', label: 'Ảnh cảnh 21' },
      { artifact_id: 'cand_222', kind: 'scene_image', label: 'Ảnh đề xuất' },
    ]
  );
  assert.equal(merged.length, 2);
  assert.deepEqual(Array.from(merged, (m) => m.artifact_id), ['orig_111', 'cand_222']);
  assert.match(aw.productionActionLabel('queued'), /chưa hoàn tất/i);
  assert.equal(aw.productionActionLabel('draft'), 'Đã lưu bản sửa');
  assert.equal(aw.defaultModeForStatus({ modes: ['readonly', 'production'] }), 'production');
  assert.equal(aw.defaultModeForStatus({ modes: ['readonly'] }), 'readonly');
  assert.equal(aw.defaultModeForStatus(null), 'readonly');
});
