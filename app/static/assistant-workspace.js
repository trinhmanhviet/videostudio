/* Antigravity Web Assistant UI for VideoStudio (MVP 1: Read-Only Analyst & Media Inspection) */
(function (global) {
  'use strict';

  const ARTIFACT_ID_RE = /^[A-Za-z0-9_-]{6,96}$/;
  const ARTIFACT_TOKEN_RE = /(!?)\[([^\]]*)\]\(artifact:\/\/([^)\s]+)\)/g;
  const TURN_STORAGE_PREFIX = 'videostudio.assistant.turn.v1.';
  const ACTIVE_CONV_KEY = 'videostudio.assistant.activeConv';

  function parseArtifactTokens(markdown) {
    const text = String(markdown || '');
    const found = [];
    let match;
    ARTIFACT_TOKEN_RE.lastIndex = 0;
    while ((match = ARTIFACT_TOKEN_RE.exec(text)) !== null) {
      const bang = match[1] === '!';
      const label = match[2] || '';
      const rawId = match[3] || '';
      if (!ARTIFACT_ID_RE.test(rawId)) continue;
      found.push({
        fullMatch: match[0],
        isImageSyntax: bang,
        label: label.trim() || rawId,
        id: rawId,
      });
    }
    return found;
  }

  function turnKeyFor(storage, convId, prompt, context) {
    const skey = TURN_STORAGE_PREFIX + String(convId || 'default');
    const identity = JSON.stringify({
      convId: String(convId || ''),
      prompt: String(prompt || '').trim(),
      context: context || null,
    });
    let saved = null;
    try {
      saved = JSON.parse(storage?.getItem(skey) || 'null');
    } catch {}
    if (saved && saved.identity === identity && saved.key) {
      return saved.key;
    }
    const nextKey = global.crypto.randomUUID();
    try {
      storage?.setItem(skey, JSON.stringify({ identity, key: nextKey }));
    } catch {}
    return nextKey;
  }

  function clearTurnKey(storage, convId) {
    try {
      storage?.removeItem?.(TURN_STORAGE_PREFIX + String(convId || 'default'));
    } catch {}
  }

  function shouldSendOnEnter(event, mobile) {
    return event.key === 'Enter' && !event.shiftKey && !event.isComposing && !mobile;
  }

  function shouldFollowMessages(scrollTop, clientHeight, scrollHeight) {
    return scrollHeight - scrollTop - clientHeight < 80;
  }

  function mergeContextArtifacts(existing = [], incoming = []) {
    const byId = new Map();
    for (const item of [...(existing || []), ...(incoming || [])]) {
      if (item && item.artifact_id) byId.set(String(item.artifact_id), item);
    }
    return [...byId.values()];
  }

  function productionActionLabel(status) {
    const labels = {
      draft: 'Đã lưu bản sửa',
      applied: 'Đã chọn ảnh mới',
      queued: 'Đã vào hàng đợi (chưa hoàn tất)',
      running: 'Đang chạy trên hàng đợi',
      uncertain: 'Đã gửi yêu cầu — kiểm tra hàng đợi',
    };
    return labels[status] || 'Đã nhận thao tác sản xuất';
  }

  function defaultModeForStatus(status) {
    return (status?.modes || []).includes('production') ? 'production' : 'readonly';
  }

  function createMediaCard(doc, token, kindMap) {
    const card = doc.createElement('div');
    card.className = 'ast-media-card';
    const hintedKind = kindMap.get(token.id) || '';
    const isVideo =
      hintedKind === 'motion_clip' ||
      hintedKind === 'final_video' ||
      (!token.isImageSyntax && /clip|video|mp4|h3|phát/i.test(token.label));

    const rawUrl = '/api/assistant/media/' + encodeURIComponent(token.id) + '?variant=raw';
    const thumbUrl = '/api/assistant/media/' + encodeURIComponent(token.id) + '?variant=thumb';

    if (isVideo) {
      const vid = doc.createElement('video');
      vid.controls = true;
      vid.preload = 'metadata';
      vid.playsInline = true;
      vid.setAttribute('playsinline', '');
      vid.src = rawUrl;
      card.append(vid);
    } else {
      const img = doc.createElement('img');
      img.loading = 'lazy';
      img.alt = token.label;
      img.src = thumbUrl;
      card.append(img);
    }

    const cap = doc.createElement('div');
    cap.className = 'ast-media-caption';
    const title = doc.createElement('span');
    title.textContent = token.label;
    const openLink = doc.createElement('a');
    openLink.href = rawUrl;
    openLink.target = '_blank';
    openLink.rel = 'noopener';
    openLink.textContent = isVideo ? 'Mở MP4 ↗' : 'Ảnh gốc HD ↗';
    cap.append(title, openLink);
    card.append(cap);
    return card;
  }

  function appendInlineFormatted(doc, parent, lineText) {
    const parts = String(lineText || '').split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
    for (const part of parts) {
      if (!part) continue;
      if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
        const c = doc.createElement('code');
        c.textContent = part.slice(1, -1);
        parent.append(c);
      } else if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
        const b = doc.createElement('strong');
        b.textContent = part.slice(2, -2);
        parent.append(b);
      } else {
        parent.append(doc.createTextNode(part));
      }
    }
  }

  function renderSafeMarkdown(doc, rawText, artifactHints = []) {
    const root = doc.createElement('div');
    root.className = 'ast-md';
    const text = String(rawText || '');
    const kindMap = new Map();
    for (const item of artifactHints || []) {
      if (item && item.artifact_id) kindMap.set(String(item.artifact_id), String(item.kind || ''));
    }

    const tokens = parseArtifactTokens(text);
    let cleaned = text;
    for (const tok of tokens) {
      cleaned = cleaned.split(tok.fullMatch).join('');
    }

    // Split fenced code blocks ```...```
    const segments = cleaned.split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
    for (let i = 0; i < segments.length; i += 3) {
      const prose = segments[i] || '';
      const lines = prose.split(/\r?\n/);
      let currentList = null;
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line) {
          currentList = null;
          continue;
        }
        const bullet = line.match(/^[-*•]\s+(.+)$/);
        if (bullet) {
          if (!currentList) {
            currentList = doc.createElement('ul');
            root.append(currentList);
          }
          const li = doc.createElement('li');
          appendInlineFormatted(doc, li, bullet[1]);
          currentList.append(li);
        } else {
          currentList = null;
          const p = doc.createElement('p');
          appendInlineFormatted(doc, p, line);
          root.append(p);
        }
      }

      if (i + 2 < segments.length) {
        const lang = segments[i + 1] || 'text';
        const codeBody = segments[i + 2] || '';
        const box = doc.createElement('div');
        box.className = 'ast-code-block';
        const head = doc.createElement('div');
        head.className = 'ast-code-head';
        const langSpan = doc.createElement('span');
        langSpan.textContent = lang;
        const copyBtn = doc.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'ast-icon-btn';
        copyBtn.textContent = 'Sao chép';
        copyBtn.onclick = async () => {
          try {
            await global.navigator?.clipboard?.writeText(codeBody.trim());
            copyBtn.textContent = 'Đã chép ✓';
            setTimeout(() => { copyBtn.textContent = 'Sao chép'; }, 1500);
          } catch {}
        };
        head.append(langSpan, copyBtn);
        const pre = doc.createElement('pre');
        pre.textContent = codeBody.replace(/\n$/, '');
        box.append(head, pre);
        root.append(box);
      }
    }

    // Also include any pre-fetched scene artifacts if the model didn't inline them all
    const renderedIds = new Set(tokens.map((t) => t.id));
    const allMediaTokens = [...tokens];
    for (const h of artifactHints || []) {
      if (h?.artifact_id && ARTIFACT_ID_RE.test(h.artifact_id) && !renderedIds.has(h.artifact_id)) {
        renderedIds.add(h.artifact_id);
        allMediaTokens.push({
          id: h.artifact_id,
          label: h.label || h.artifact_id,
          isImageSyntax: h.kind !== 'motion_clip' && h.kind !== 'final_video',
        });
      }
    }

    if (allMediaTokens.length) {
      const grid = doc.createElement('div');
      grid.className = 'ast-media-grid';
      for (const tok of allMediaTokens) {
        grid.append(createMediaCard(doc, tok, kindMap));
      }
      root.append(grid);
    }
    return root;
  }

  const exported = {
    parseArtifactTokens,
    renderSafeMarkdown,
    turnKeyFor,
    shouldSendOnEnter,
    shouldFollowMessages,
    mergeContextArtifacts,
    productionActionLabel,
    defaultModeForStatus,
  };
  global.AssistantWorkspace = exported;
  if (typeof document === 'undefined') return;

  // ---- Browser Interactive Controller ----
  const state = {
    authenticated: false,
    actor: '',
    authSource: '',
    csrfToken: '',
    authError: '',
    status: null,
    models: [],
    conversations: [],
    activeConvId: null,
    eventsByConv: new Map(),      // convId -> Array<event>
    seenSeqsByConv: new Map(),    // convId -> Set<seq>
    lastSeqByConv: new Map(),     // convId -> number
    runStateByConv: new Map(),    // convId -> 'idle' | 'running'
    attachedContext: null,        // {job_id, project, scene_index, scene_id, narration}
    pendingUploads: [],           // [{artifact_id, label, sha256}]
    uploading: false,
    draftText: '',
    selectedModel: 'gemini-helium-low',
    mode: 'readonly',
    mobileSidebarOpen: false,
    returnRoute: 'queue',
    drawerOpen: false,
    currentRoute: 'batch',
    pageRoot: null,
    drawerBody: null,
    fabBtn: null,
    drawerBackdrop: null,
    sse: null,
    sseConvId: null,
    sending: false,
  };

  try {
    state.activeConvId = global.localStorage?.getItem(ACTIVE_CONV_KEY) || null;
  } catch {}

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };

  async function apiFetch(path, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) && state.csrfToken) {
      headers['X-Assistant-CSRF'] = state.csrfToken;
    }
    const resp = await fetch(path, { ...options, method, headers, credentials: 'same-origin' });
    const data = await resp.json().catch(() => ({ detail: 'Phản hồi không hợp lệ' }));
    if (!resp.ok) {
      const err = new Error(data.detail || `HTTP ${resp.status}`);
      err.status = resp.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function bootstrap() {
    const requestedContext = state.attachedContext;
    try {
      const sess = await apiFetch('/api/assistant/session');
      state.authenticated = true;
      state.actor = sess.actor || '';
      state.authSource = sess.source || '';
      state.csrfToken = sess.csrf_token || '';
      state.authError = '';
    } catch (err) {
      if (err.status === 401 || err.status === 403) {
        state.authenticated = false;
        state.authError = err.message;
        renderAll();
        return;
      }
      state.authError = err.message;
      renderAll();
      return;
    }

    const [stRes, modRes, convRes] = await Promise.allSettled([
      apiFetch('/api/assistant/status'),
      apiFetch('/api/assistant/models'),
      apiFetch('/api/assistant/conversations'),
    ]);
    if (stRes.status === 'fulfilled') {
      state.status = stRes.value;
      state.mode = defaultModeForStatus(state.status);
    }
    if (modRes.status === 'fulfilled') state.models = modRes.value.models || [];
    if (convRes.status === 'fulfilled') state.conversations = convRes.value.conversations || [];

    if (!state.conversations.length) {
      await createNewConversation('Phiên sản xuất VideoStudio');
    } else {
      const stillValid = state.conversations.find((c) => c.id === state.activeConvId);
      await selectConversation((stillValid || state.conversations[0]).id);
    }
    if (requestedContext) state.attachedContext = requestedContext;
    renderAll();
  }

  async function createNewConversation(title = 'Cuộc trò chuyện mới') {
    const mode = defaultModeForStatus(state.status);
    const res = await apiFetch('/api/assistant/conversations', {
      method: 'POST',
      body: JSON.stringify({
        title,
        model: state.selectedModel || '',
        mode,
        scoped_job_id: state.attachedContext?.job_id || null,
        context: state.attachedContext || null,
      }),
    });
    const conv = res.conversation;
    state.conversations = [conv, ...state.conversations.filter((c) => c.id !== conv.id)];
    await selectConversation(conv.id);
    return conv;
  }

  async function selectConversation(convId) {
    state.activeConvId = convId;
    try {
      global.localStorage?.setItem(ACTIVE_CONV_KEY, convId);
    } catch {}
    const detail = await apiFetch('/api/assistant/conversations/' + encodeURIComponent(convId));
    const conv = detail.conversation;
    state.mode = conv.mode || 'readonly';
    const lastContext = [...(detail.events || [])].reverse().find(e=>e.kind==='user_message' && e.payload?.context)?.payload.context;
    state.attachedContext = conv.context || lastContext || (conv.scoped_job_id ? {job_id:conv.scoped_job_id} : null);
    state.selectedModel = conv.model || state.selectedModel || 'gemini-helium-low';
    state.runStateByConv.set(convId, conv.run_state || 'idle');

    const evList = [];
    const seen = new Set();
    let maxSeq = 0;
    for (const ev of detail.events || []) {
      seen.add(ev.seq);
      maxSeq = Math.max(maxSeq, ev.seq);
      evList.push(ev);
    }
    state.eventsByConv.set(convId, evList);
    state.seenSeqsByConv.set(convId, seen);
    state.lastSeqByConv.set(convId, maxSeq);
    connectSse(convId);
    renderAll();
  }

  function ingestEvent(convId, ev) {
    if (!ev || typeof ev.seq !== 'number') return;
    let seen = state.seenSeqsByConv.get(convId);
    if (!seen) {
      seen = new Set();
      state.seenSeqsByConv.set(convId, seen);
    }
    if (seen.has(ev.seq)) return;
    seen.add(ev.seq);
    const list = state.eventsByConv.get(convId) || [];
    list.push(ev);
    state.eventsByConv.set(convId, list);
    state.lastSeqByConv.set(convId, Math.max(state.lastSeqByConv.get(convId) || 0, ev.seq));

    if (ev.kind === 'status' && ev.payload?.status) {
      const st = ev.payload.status;
      state.runStateByConv.set(convId, st === 'running' ? 'running' : 'idle');
    } else if (ev.kind === 'error') {
      state.runStateByConv.set(convId, 'idle');
    }
    renderMessagesOnly();
    updateControlStates();
  }

  function connectSse(convId) {
    if (state.sse) {
      try { state.sse.close(); } catch {}
      state.sse = null;
    }
    if (!convId || !state.authenticated) return;
    state.sseConvId = convId;
    const after = state.lastSeqByConv.get(convId) || 0;
    const url = `/api/assistant/conversations/${encodeURIComponent(convId)}/events?stream=1&after=${after}`;
    const es = new EventSource(url);
    state.sse = es;
    es.addEventListener('assistant', (msg) => {
      try {
        ingestEvent(convId, JSON.parse(msg.data));
      } catch {}
    });
    es.addEventListener('run_state', (msg) => {
      try {
        const d = JSON.parse(msg.data);
        state.runStateByConv.set(convId, d.run_state || 'idle');
        updateControlStates();
      } catch {}
    });
    es.onerror = () => {
      try { es.close(); } catch {}
      if (state.sse === es) {
        state.sse = null;
        setTimeout(() => {
          if (state.activeConvId === convId && (state.currentRoute === 'assistant' || state.drawerOpen)) {
            connectSse(convId);
          }
        }, 1500);
      }
    };
  }

  async function uploadImageFiles(fileList) {
    const files = Array.from(fileList || []).filter((f) => f && (/^image\/(png|jpeg|webp)$/i.test(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name || '')));
    if (!files.length) return;
    state.uploading = true;
    renderAll();
    try {
      for (const file of files.slice(0, 10)) {
        const headers = {
          'Content-Type': file.type || 'image/png',
          'X-Assistant-Filename': encodeURIComponent(file.name || 'anh-dinh-kem.png'),
        };
        if (state.csrfToken) headers['X-Assistant-CSRF'] = state.csrfToken;
        if (state.activeConvId) headers['X-Assistant-Conversation-Id'] = state.activeConvId;
        const resp = await fetch('/api/assistant/uploads', {
          method: 'POST',
          headers,
          body: file,
          credentials: 'same-origin',
        });
        const data = await resp.json().catch(() => ({ detail: 'Không tải được ảnh lên' }));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        if (!state.pendingUploads.some((u) => u.artifact_id === data.artifact_id)) {
          state.pendingUploads.push({
            artifact_id: data.artifact_id,
            label: data.label || file.name || 'Ảnh đính kèm',
            sha256: data.sha256 || '',
          });
        }
      }
    } catch (err) {
      global.alert?.(err.message || 'Không tải được ảnh đính kèm.');
    } finally {
      state.uploading = false;
      renderAll();
    }
  }

  async function sendPrompt(customPrompt = null) {
    const prompt = String(customPrompt != null ? customPrompt : state.draftText).trim();
    if (!prompt || state.sending || state.uploading) return;
    if (!state.activeConvId) await createNewConversation(prompt.slice(0, 48));
    const convId = state.activeConvId;
    const baseCtx = state.attachedContext ? { ...state.attachedContext } : {};
    if (state.pendingUploads.length) {
      baseCtx.uploaded_images = state.pendingUploads.map((u) => ({
        artifact_id: u.artifact_id,
        label: u.label,
        sha256: u.sha256,
      }));
    }
    const ctx = Object.keys(baseCtx).length ? baseCtx : null;
    const clientTurnId = turnKeyFor(global.localStorage, convId, prompt, ctx);

    state.sending = true;
    state.runStateByConv.set(convId, 'running');
    updateControlStates();
    try {
      await apiFetch(`/api/assistant/conversations/${encodeURIComponent(convId)}/messages`, {
        method: 'POST',
        body: JSON.stringify({
          client_turn_id: clientTurnId,
          prompt,
          model: state.selectedModel || '',
          context: ctx,
        }),
      });
      clearTurnKey(global.localStorage, convId);
      if (customPrompt == null) state.draftText = '';
      state.pendingUploads = [];
      // Auto-title untitled conversation from first prompt
      const convMeta = state.conversations.find((c) => c.id === convId);
      if (convMeta && (!convMeta.events_loaded && /Cuộc trò chuyện mới|Phiên phân tích/.test(convMeta.title))) {
        const newTitle = (ctx?.project ? `[${ctx.project}${ctx.scene_index ? ' · C' + ctx.scene_index : ''}] ` : '') + prompt.slice(0, 48);
        convMeta.title = newTitle;
        convMeta.events_loaded = true;
        apiFetch(`/api/assistant/conversations/${encodeURIComponent(convId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ title: newTitle }),
        }).catch(() => {});
      }
      if (!state.sse || state.sseConvId !== convId) connectSse(convId);
      renderAll();
    } catch (err) {
      state.runStateByConv.set(convId, 'idle');
      global.alert?.(err.message);
    } finally {
      state.sending = false;
      updateControlStates();
    }
  }

  async function cancelActiveTurn() {
    if (!state.activeConvId) return;
    try {
      await apiFetch(`/api/assistant/conversations/${encodeURIComponent(state.activeConvId)}/cancel`, {
        method: 'POST',
        body: '{}',
      });
    } catch {}
  }

  function buildTimelineNodes(convId) {
    const events = state.eventsByConv.get(convId) || [];
    const frag = document.createDocumentFragment();
    if (!events.length) {
      const welcome = el('div', 'ast-welcome');
      const mark = el('div', 'ast-welcome-mark', '✦');
      const p1 = el('h2', '', 'Tôi có thể giúp gì?');
      const p2 = el(
        'p',
        'notice',
        state.mode === 'production' ? 'Sửa ảnh cảnh, tạo chuyển động hoặc thêm kịch bản mới vào hàng đợi.' : 'Xem tiến độ video, kiểm tra ảnh cảnh hoặc cùng tìm cách sửa lỗi.'
      );
      welcome.append(mark, p1, p2);
      frag.append(welcome);
      return frag;
    }

    // Group events by turn_id so streaming deltas collapse cleanly once assistant_message arrives
    const turnsOrder = [];
    const byTurn = new Map();
    for (const ev of events) {
      if (!byTurn.has(ev.turn_id)) {
        byTurn.set(ev.turn_id, []);
        turnsOrder.push(ev.turn_id);
      }
      byTurn.get(ev.turn_id).push(ev);
    }

    for (const tid of turnsOrder) {
      const tev = byTurn.get(tid) || [];
      let finalMsg = null;
      let deltaBuf = '';
      let contextArtifacts = [];

      for (const ev of tev) {
        if (ev.kind === 'user_message') {
          const box = el('div', 'ast-msg user');
          const ctx = ev.payload?.context;
          if (ctx && (ctx.project || ctx.job_id)) {
            const tag = el(
              'div',
              'ast-context-tag',
              `📎 ${ctx.project || ctx.job_id.slice(0, 8)}${ctx.scene_index ? ' · Cảnh ' + ctx.scene_index : ''}`
            );
            box.append(tag);
          }
          if (Array.isArray(ctx?.uploaded_images) && ctx.uploaded_images.length) {
            const upRow = el('div', 'ast-upload-strip');
            for (const u of ctx.uploaded_images) {
              if (!ARTIFACT_ID_RE.test(String(u?.artifact_id || ''))) continue;
              const img = el('img', 'ast-upload-thumb');
              img.src = '/api/assistant/media/' + encodeURIComponent(u.artifact_id) + '?variant=thumb';
              img.alt = u.label || 'Ảnh đính kèm';
              img.loading = 'lazy';
              upRow.append(img);
            }
            if (upRow.children.length) box.append(upRow);
          }
          box.append(el('div', '', ev.payload?.text || ''));
          frag.append(box);
        } else if (ev.kind === 'context_artifacts') {
          contextArtifacts = mergeContextArtifacts(contextArtifacts, ev.payload?.artifacts || []);
        } else if (ev.kind === 'tool_call') {
          const strip = el(
            'div',
            'ast-tool-strip',
            `🔍 Công cụ: ${ev.payload?.tool_name || 'tool'} (${ev.payload?.state || 'ACTIVE'})`
          );
          frag.append(strip);
        } else if (ev.kind === 'production_action') {
          const result=ev.payload?.result || {};
          const card=el('div','ast-production-action');
          card.append(el('strong','',productionActionLabel(result.status)));
          if(result.message)card.append(el('p','',result.message));
          if(result.job_id){
            const open=el('button','secondary','Mở chi tiết video');open.type='button';
            open.onclick=()=>global.openProject?.(result.project || '',result.job_id);card.append(open);
          }
          frag.append(card);
        } else if (ev.kind === 'assistant_delta') {
          deltaBuf += ev.payload?.text_delta || '';
        } else if (ev.kind === 'assistant_message') {
          finalMsg = ev.payload;
        } else if (ev.kind === 'error') {
          const isQuota = ev.payload?.status === 'quota_exceeded';
          const errBox = el('div', 'ast-msg ' + (isQuota ? 'quota' : 'error'));
          errBox.textContent = (isQuota ? '⚠️ Hạn mức Antigravity: ' : '⛔ ') + (ev.payload?.message || 'Lỗi không xác định');
          frag.append(errBox);
        } else if (ev.kind === 'status' && ['interrupted', 'cancelled'].includes(ev.payload?.status)) {
          const stBox = el('div', 'ast-tool-strip', 'ℹ️ ' + (ev.payload?.message || ev.payload?.status));
          frag.append(stBox);
        }
      }

      if (finalMsg) {
        const box = el('div', 'ast-msg assistant');
        box.append(renderSafeMarkdown(document, finalMsg.text || '', finalMsg.artifacts || contextArtifacts));
        frag.append(box);
      } else if (deltaBuf) {
        const box = el('div', 'ast-msg assistant');
        box.append(renderSafeMarkdown(document, deltaBuf, contextArtifacts));
        frag.append(box);
      }
    }
    return frag;
  }

  function buildLoginCard() {
    const card = el('div', 'ast-login-card');
    card.append(
      el('h3', '', '🔐 Xác thực Chủ máy cho Trợ lý AI'),
      el(
        'p',
        'notice',
        'Khi truy cập từ điện thoại qua Cloudflare Access (videostudio.multigen.store), bạn được đăng nhập tự động. Khi mở trực tiếp trên máy nhà (127.0.0.1), hãy dán khóa chủ máy trong tệp data/assistant-owner.key một lần để lưu phiên an toàn.'
      )
    );
    if (state.authError) card.append(el('p', 'error', state.authError));
    const inp = el('input');
    inp.type = 'password';
    inp.placeholder = 'Dán mã từ data/assistant-owner.key…';
    inp.autocomplete = 'current-password';
    const btn = el('button', '', 'Đăng nhập chủ máy');
    btn.type = 'button';
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        await apiFetch('/api/assistant/auth/local', {
          method: 'POST',
          body: JSON.stringify({ owner_key: inp.value.trim() }),
        });
        await bootstrap();
      } catch (err) {
        state.authError = err.message;
        renderAll();
      } finally {
        btn.disabled = false;
      }
    };
    inp.onkeydown = (e) => {
      if (e.key === 'Enter') btn.click();
    };
    card.append(inp, btn);
    return card;
  }

  function buildMainChatPanel(isDrawer) {
    const main = el('div', 'ast-main');
    const top = el('div', 'ast-topbar');
    const badges = el('div', 'ast-badges');
    const nav = el('div', 'ast-chat-nav');

    if (!isDrawer) {
      const mobBtn = el('button', 'secondary ast-mobile-toggle ast-header-icon', '☰');
      mobBtn.type = 'button';
      mobBtn.setAttribute('aria-label', 'Mở lịch sử hội thoại');
      mobBtn.setAttribute('aria-expanded', String(state.mobileSidebarOpen));
      mobBtn.onclick = () => {
        state.mobileSidebarOpen = !state.mobileSidebarOpen;
        renderAll();
      };
      nav.append(mobBtn);
    }

    badges.append(el('span', 'ast-pill ok', state.mode==='production' ? 'Sản xuất video' : 'Chỉ đọc & Phân tích'));
    const sb = state.status?.sandbox;
    if (sb) {
      badges.append(
        el(
          'span',
          'ast-pill ' + (sb.enforced ? 'ok' : 'warn'),
          sb.enforced ? '✓ Sandbox cách ly' : '⚠ Chỉ đọc nghiêm ngặt'
        )
      );
    }

    const heading = el('div', 'ast-chat-heading');
    const modeSel=el('select','ast-mode-select');modeSel.setAttribute('aria-label','Chế độ trợ lý');
    for(const [value,label] of [['readonly','Trợ lý AI · Chỉ đọc'],['production','Trợ lý AI · Sản xuất']]){
      const option=el('option','',label);option.value=value;
      option.disabled=value==='production' && !(state.status?.modes || []).includes('production');modeSel.append(option);
    }
    modeSel.value=state.mode;
    modeSel.disabled=state.runStateByConv.get(state.activeConvId)==='running';
    modeSel.onchange=async()=>{
      const next=modeSel.value,previous=state.mode;
      try{
        if(!state.activeConvId)await createNewConversation();
        const res=await apiFetch(`/api/assistant/conversations/${encodeURIComponent(state.activeConvId)}`,{method:'PATCH',body:JSON.stringify({mode:next})});
        state.mode=res.conversation.mode;
        const c=state.conversations.find(c=>c.id===state.activeConvId);if(c)c.mode=state.mode;
        renderAll();
      }catch(err){state.mode=previous;modeSel.value=previous;global.alert?.(err.message);}
    };
    heading.append(modeSel);
    const rightControls = el('div', 'ast-chat-actions');
    const modelSel = el('select', 'ast-model-select');
    modelSel.setAttribute('aria-label', 'Chọn model Antigravity');
    const defOpt = el('option', '', 'Model mặc định (CLI)');
    defOpt.value = '';
    modelSel.append(defOpt);
    for (const m of state.models) {
      const opt = el('option', '', m.label || m.id);
      opt.value = m.id;
      modelSel.append(opt);
    }
    modelSel.value = state.selectedModel || '';
    modelSel.onchange = async () => {
      state.selectedModel = modelSel.value;
      if (state.activeConvId) {
        apiFetch(`/api/assistant/conversations/${encodeURIComponent(state.activeConvId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ model: state.selectedModel }),
        }).catch(() => {});
      }
    };
    heading.append(modelSel);
    const fresh = el('button', 'secondary ast-header-icon', '+');
    fresh.type = 'button';
    fresh.setAttribute('aria-label', 'Cuộc trò chuyện mới');
    fresh.title = 'Cuộc trò chuyện mới';
    fresh.onclick = () => createNewConversation();
    const info = el('button', 'secondary ast-header-icon', '⋯');
    info.type = 'button';
    info.setAttribute('aria-label', 'Thông tin phiên');
    info.setAttribute('aria-expanded', 'false');
    const sessionInfo = el('div', 'ast-session-info');
    sessionInfo.hidden = true;
    sessionInfo.append(badges);
    info.onclick = () => {
      sessionInfo.hidden = !sessionInfo.hidden;
      info.setAttribute('aria-expanded', String(!sessionInfo.hidden));
    };
    rightControls.append(fresh, info);

    if (isDrawer) {
      const expandBtn = el('button', 'secondary', '⤢ Toàn trang');
      expandBtn.type = 'button';
      expandBtn.onclick = () => {
        toggleDrawer(false);
        document.querySelector('[data-studio-nav="assistant"]')?.click();
      };
      const closeBtn = el('button', 'secondary', '✕');
      closeBtn.type = 'button';
      closeBtn.onclick = () => toggleDrawer(false);
      rightControls.append(expandBtn, closeBtn);
    }

    top.append(nav, heading, rightControls);

    const msgBox = el('div', 'ast-messages');
    msgBox.dataset.astMessages = isDrawer ? 'drawer' : 'page';
    msgBox.append(buildTimelineNodes(state.activeConvId));

    const composer = el('div', 'ast-composer');
    if (state.attachedContext) {
      const ctxBar = el('div', 'ast-context-tag');
      const c = state.attachedContext;
      ctxBar.append(
        el('span', '', `📎 Đang gắn: ${c.project || c.job_id}${c.scene_index ? ' · Cảnh ' + c.scene_index : ''}`)
      );
      const rm = el('button', 'ast-icon-btn', '✕');
      rm.type = 'button';
      rm.onclick = () => {
        const active=state.conversations.find(c=>c.id===state.activeConvId);
        if(active?.scoped_job_id){
          apiFetch(`/api/assistant/conversations/${encodeURIComponent(state.activeConvId)}`,{method:'PATCH',body:JSON.stringify({scoped_job_id:null,context_json:null})})
            .then(res=>{Object.assign(active,res.conversation);state.attachedContext=null;renderAll();}).catch(err=>global.alert?.(err.message));
          return;
        }
        state.attachedContext = null;
        renderAll();
      };
      ctxBar.append(rm);
      composer.append(ctxBar);
    }

    const chips = el('div', 'ast-quick-chips');
    const suggestions = state.attachedContext?.scene_index
      ? [
          ['Kiểm tra cảnh này', `Phân tích lỗi QA và hướng nhìn/trang phục của cảnh ${state.attachedContext.scene_index}, kèm ảnh và clip H3`],
          ['Gợi ý sửa ảnh', `Đề xuất visual_prompt sửa lỗi cho cảnh ${state.attachedContext.scene_index}`],
        ]
      : [
          ['Tiến độ video', 'Tóm tắt các video vừa chạy gần đây trên VideoStudio'],
          ['Kiểm tra lỗi', 'Kiểm tra xem có job nào đang lỗi hoặc dừng giữa chừng không'],
        ];
    for (const [label, prompt] of suggestions) {
      const cb = el('button', 'ast-chip-btn', label);
      cb.type = 'button';
      cb.onclick = () => sendPrompt(prompt);
      chips.append(cb);
    }
    if (!(state.eventsByConv.get(state.activeConvId) || []).length) msgBox.append(chips);

    if (state.pendingUploads.length || state.uploading) {
      const strip = el('div', 'ast-upload-strip');
      for (const item of state.pendingUploads) {
        const chip = el('div', 'ast-upload-chip');
        const thumb = el('img', 'ast-upload-thumb');
        thumb.src = '/api/assistant/media/' + encodeURIComponent(item.artifact_id) + '?variant=thumb';
        thumb.alt = item.label || 'Ảnh đính kèm';
        const name = el('span', '', item.label || 'Ảnh đính kèm');
        const rm = el('button', 'ast-icon-btn', '✕');
        rm.type = 'button';
        rm.setAttribute('aria-label', 'Gỡ ảnh đính kèm');
        rm.onclick = () => {
          state.pendingUploads = state.pendingUploads.filter((x) => x.artifact_id !== item.artifact_id);
          renderAll();
        };
        chip.append(thumb, name, rm);
        strip.append(chip);
      }
      if (state.uploading) strip.append(el('span', 'notice', 'Đang tải ảnh lên…'));
      composer.append(strip);
    }

    const inputRow = el('div', 'ast-input-row');
    const fileInput = el('input');
    fileInput.type = 'file';
    fileInput.accept = 'image/png,image/jpeg,image/webp';
    fileInput.multiple = true;
    fileInput.hidden = true;
    fileInput.onchange = () => {
      if (fileInput.files?.length) uploadImageFiles(fileInput.files);
      fileInput.value = '';
    };
    const attachBtn = el('button', 'secondary ast-attach-button', '📎');
    attachBtn.type = 'button';
    attachBtn.title = 'Đính kèm ảnh tư liệu (PNG/JPG/WebP)';
    attachBtn.setAttribute('aria-label', 'Đính kèm ảnh tư liệu');
    attachBtn.disabled = state.uploading;
    attachBtn.onclick = () => fileInput.click();
    const ta = el('textarea', 'ast-textarea');
    ta.placeholder = state.attachedContext?.scene_index
      ? `Hỏi về cảnh ${state.attachedContext.scene_index}…`
      : 'Hỏi Trợ lý AI hoặc dán/đính kèm ảnh tư liệu…';
    ta.rows = 1;
    ta.setAttribute('aria-label', 'Tin nhắn cho trợ lý');
    ta.value = state.draftText;
    const resizeInput = () => {
      ta.style.height = 'auto';
      ta.style.height = Math.min(ta.scrollHeight, 144) + 'px';
    };
    ta.oninput = () => {
      state.draftText = ta.value;
      resizeInput();
    };
    ta.onpaste = (e) => {
      const items = Array.from(e.clipboardData?.items || []);
      const imgs = items.filter((it) => it.kind === 'file' && /^image\//i.test(it.type)).map((it) => it.getAsFile()).filter(Boolean);
      if (imgs.length) {
        e.preventDefault();
        uploadImageFiles(imgs);
      }
    };
    ta.onkeydown = (e) => {
      if (shouldSendOnEnter(e, global.matchMedia?.('(max-width: 860px)').matches)) {
        e.preventDefault();
        sendPrompt();
      }
    };

    const isRunning = state.runStateByConv.get(state.activeConvId) === 'running';
    const sendBtn = el('button', 'ast-send-button', '↑');
    sendBtn.type = 'button';
    sendBtn.setAttribute('aria-label', 'Gửi tin nhắn');
    sendBtn.dataset.astSendBtn = '1';
    sendBtn.disabled = isRunning || state.sending || state.uploading;
    sendBtn.hidden = isRunning;
    sendBtn.onclick = () => sendPrompt();

    const stopBtn = el('button', 'secondary ast-send-button', '■');
    stopBtn.type = 'button';
    stopBtn.setAttribute('aria-label', 'Dừng trả lời');
    stopBtn.dataset.astStopBtn = '1';
    stopBtn.hidden = !isRunning;
    stopBtn.onclick = () => cancelActiveTurn();

    inputRow.append(fileInput, attachBtn, ta, stopBtn, sendBtn);
    composer.append(inputRow);

    main.append(top, sessionInfo, msgBox, composer);
    setTimeout(() => {
      msgBox.scrollTop = msgBox.scrollHeight;
      resizeInput();
    }, 0);
    return main;
  }

  function renderPage() {
    if (!state.pageRoot) return;
    if (!state.authenticated) {
      state.pageRoot.replaceChildren(buildLoginCard());
      return;
    }
    const shell = el('div', 'ast-shell');
    const shade = el('button', 'ast-history-backdrop');
    shade.type = 'button';
    shade.setAttribute('aria-label', 'Đóng lịch sử hội thoại');
    shade.hidden = !state.mobileSidebarOpen;
    shade.onclick = () => { state.mobileSidebarOpen = false; renderAll(); };
    const side = el('aside', 'ast-sidebar' + (state.mobileSidebarOpen ? ' open' : ''));
    const sideHead = el('div', 'ast-history-heading');
    sideHead.append(el('strong', '', 'Hội thoại'));
    const closeHistory = el('button', 'secondary ast-header-icon ast-mobile-only', '✕');
    closeHistory.type = 'button';
    closeHistory.setAttribute('aria-label', 'Đóng lịch sử');
    closeHistory.onclick = () => { state.mobileSidebarOpen = false; renderAll(); };
    sideHead.append(closeHistory);
    side.append(sideHead);
    const newBtn = el('button', '', '+ Cuộc trò chuyện mới');
    newBtn.type = 'button';
    newBtn.onclick = () => createNewConversation();
    side.append(newBtn);

    const list = el('div', 'ast-conv-list');
    for (const c of state.conversations) {
      const item = el('div', 'ast-conv-item' + (c.id === state.activeConvId ? ' active' : ''));
      const title = el('span', 'ast-conv-title', (c.pinned ? '📌 ' : '') + (c.title || 'Cuộc trò chuyện'));
      item.onclick = () => {
        state.mobileSidebarOpen = false;
        selectConversation(c.id);
      };
      const acts = el('div', 'ast-conv-actions');
      const del = el('button', 'ast-icon-btn', '✕');
      del.type = 'button';
      del.title = 'Xóa cuộc trò chuyện';
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!global.confirm?.('Xóa cuộc trò chuyện này?')) return;
        await apiFetch(`/api/assistant/conversations/${encodeURIComponent(c.id)}`, { method: 'DELETE' });
        state.conversations = state.conversations.filter((x) => x.id !== c.id);
        if (state.activeConvId === c.id) {
          if (state.conversations.length) await selectConversation(state.conversations[0].id);
          else await createNewConversation();
        }
        renderAll();
      };
      acts.append(del);
      item.append(title, acts);
      list.append(item);
    }
    side.append(list);
    const backToStudio = el('button', 'secondary ast-mobile-only ast-return-studio', '‹ VideoStudio');
    backToStudio.type = 'button';
    backToStudio.setAttribute('aria-label', 'Về VideoStudio');
    backToStudio.onclick = () => document.querySelector(`[data-studio-nav="${state.returnRoute}"]`)?.click();
    side.append(backToStudio);
    shell.append(shade, side, buildMainChatPanel(false));
    state.pageRoot.replaceChildren(shell);
  }

  function ensureFloatingUi() {
    if (state.fabBtn) return;
    const fab = el('button', 'ast-fab', '✨ Trợ lý AI');
    fab.type = 'button';
    fab.id = 'assistantFab';
    fab.onclick = () => toggleDrawer(true);
    document.body.append(fab);
    state.fabBtn = fab;

    const backdrop = el('div', 'ast-drawer-backdrop');
    backdrop.hidden = true;
    backdrop.onclick = (e) => {
      if (e.target === backdrop) toggleDrawer(false);
    };
    const drawer = el('aside', 'ast-drawer');
    backdrop.append(drawer);
    document.body.append(backdrop);
    state.drawerBackdrop = backdrop;
    state.drawerBody = drawer;
  }

  function renderDrawer() {
    ensureFloatingUi();
    state.fabBtn.hidden = state.currentRoute === 'assistant' || state.drawerOpen;
    state.drawerBackdrop.hidden = !state.drawerOpen;
    if (!state.drawerOpen) return;
    if (!state.authenticated) {
      const wrap = el('div', 'ast-main');
      const top = el('div', 'ast-topbar');
      const closeBtn = el('button', 'secondary', '✕ Đóng');
      closeBtn.type = 'button';
      closeBtn.onclick = () => toggleDrawer(false);
      top.append(el('strong', '', 'Trợ lý AI VideoStudio'), closeBtn);
      wrap.append(top, buildLoginCard());
      state.drawerBody.replaceChildren(wrap);
      return;
    }
    state.drawerBody.replaceChildren(buildMainChatPanel(true));
  }

  function renderMessagesOnly() {
    if (!state.activeConvId) return;
    for (const box of document.querySelectorAll('[data-ast-messages]')) {
      const follow = shouldFollowMessages(box.scrollTop, box.clientHeight, box.scrollHeight);
      const oldTop = box.scrollTop;
      box.replaceChildren(buildTimelineNodes(state.activeConvId));
      box.scrollTop = follow ? box.scrollHeight : oldTop;
    }
  }

  function updateControlStates() {
    const isRunning = state.runStateByConv.get(state.activeConvId) === 'running';
    for (const b of document.querySelectorAll('[data-ast-send-btn]')) {
      b.disabled = isRunning || state.sending;
      b.hidden = isRunning;
      b.textContent = '↑';
    }
    for (const b of document.querySelectorAll('[data-ast-stop-btn]')) {
      b.hidden = !isRunning;
    }
    for (const s of document.querySelectorAll('.ast-mode-select')) {
      s.disabled = isRunning;
    }
  }

  function renderAll() {
    if (state.currentRoute === 'assistant') renderPage();
    renderDrawer();
  }

  async function toggleDrawer(open) {
    if (open !== false && global.matchMedia?.('(max-width: 860px)').matches) {
      document.querySelector('[data-studio-nav="assistant"]')?.click();
      return;
    }
    ensureFloatingUi();
    state.drawerOpen = open !== undefined ? Boolean(open) : !state.drawerOpen;
    if (state.drawerOpen && !state.authenticated) {
      await bootstrap();
    } else {
      renderAll();
    }
  }

  async function loadPage(container) {
    state.pageRoot = container;
    state.currentRoute = 'assistant';
    state.drawerOpen = false;
    document.body.classList.add('ast-chat-page');
    ensureFloatingUi();
    if (!state.authenticated) {
      await bootstrap();
    } else {
      renderAll();
    }
  }

  async function openWithContext(ctx) {
    state.attachedContext = ctx ? { ...ctx } : null;
    if (state.currentRoute === 'assistant') {
      renderAll();
    } else {
      await toggleDrawer(true);
    }
    const active=state.conversations.find(c=>c.id===state.activeConvId);
    state.attachedContext=ctx ? {...ctx} : null;
    if(state.authenticated && active?.scoped_job_id && ctx?.job_id && active.scoped_job_id!==ctx.job_id)await createNewConversation();
    renderAll();
  }

  function onRouteChange(routeName) {
    if (routeName === 'assistant' && state.currentRoute !== 'assistant') {
      state.returnRoute = ['batch','story','queue','library','calendar','settings'].includes(state.currentRoute) ? state.currentRoute : 'queue';
    }
    state.currentRoute = routeName;
    document.body.classList.toggle('ast-chat-page', routeName === 'assistant');
    if (routeName !== 'assistant') state.mobileSidebarOpen = false;
    ensureFloatingUi();
    if (routeName === 'assistant') state.drawerOpen = false;
    state.fabBtn.hidden = routeName === 'assistant' || state.drawerOpen;
    state.drawerBackdrop.hidden = !state.drawerOpen;
  }

  Object.assign(exported, {
    loadPage,
    openWithContext,
    toggleDrawer,
    onRouteChange,
  });

  function updateChatViewport() {
    const viewport = global.visualViewport;
    document.documentElement.style.setProperty('--ast-viewport-height', `${viewport?.height || global.innerHeight}px`);
    document.documentElement.style.setProperty('--ast-viewport-top', `${viewport?.offsetTop || 0}px`);
  }
  global.addEventListener('resize', updateChatViewport);
  global.visualViewport?.addEventListener('resize', updateChatViewport);
  global.visualViewport?.addEventListener('scroll', updateChatViewport);
  updateChatViewport();

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ensureFloatingUi);
  } else {
    ensureFloatingUi();
  }
})(typeof window === 'undefined' ? globalThis : window);
