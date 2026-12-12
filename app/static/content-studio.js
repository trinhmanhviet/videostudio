/* The shell reuses the established project, admission and editor actions. */
(function (global) {
  'use strict';
  const PENDING_KEY = 'videostudio.factory.pending.v1';
  const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  function normalizeItem(value, index) {
    const item = typeof value === 'string' ? {text:value} : value;
    if (!item || typeof item !== 'object' || typeof item.text !== 'string' || !item.text.trim()) throw Error('Mục '+(index+1)+' chưa có nội dung.');
    if (item.text.trim().length > 100000) throw Error('Mục '+(index+1)+' quá dài (tối đa 100.000 ký tự).');
    const result = {text:item.text.trim()};
    if (item.title != null && String(item.title).trim()) result.title = String(item.title).trim().slice(0,200);
    if (item.duration_seconds != null && item.duration_seconds !== '') {
      const duration = Number(item.duration_seconds);
      if (!Number.isFinite(duration) || duration <= 0) throw Error('Thời lượng mục '+(index+1)+' phải lớn hơn 0.');
      result.duration_seconds = duration;
    }
    // Optional per-video settings for the batch page: style news|case|meme (or Vietnamese names), input idea|script.
    if (item.style != null && String(item.style).trim()) {
      const raw = String(item.style).trim().toLowerCase();
      const style = {news:'news',case:'case',meme:'meme','tin tức':'news','vụ án':'case','meme hài':'meme','hài':'meme'}[raw];
      if (!style) throw Error('Phong cách mục '+(index+1)+' không hợp lệ (news, case hoặc meme).');
      result.style = style;
    }
    if (item.input_mode != null && String(item.input_mode).trim()) {
      const mode = String(item.input_mode).trim().toLowerCase();
      if (!['idea','script'].includes(mode)) throw Error('Nguồn nội dung mục '+(index+1)+' phải là idea hoặc script.');
      result.input_mode = mode;
    }
    if(item.speech_batch_size!=null){const size=Number(item.speech_batch_size);if(!Number.isInteger(size)||size<1||size>512)throw Error('Batch giọng đọc mục '+(index+1)+' phải là số nguyên từ 1 đến 512.');result.speech_batch_size=size;}
    if(item.image_provider!=null){if(!['comfy','flow','chatgpt','meta'].includes(item.image_provider))throw Error('Dịch vụ ảnh mục '+(index+1)+' không hợp lệ.');result.image_provider=item.image_provider;}
    for(const [key,values] of [['speech_engine',['vieneu','khanhtts']],['speech_rhythm',['natural','story']],['motion_mode',['still','h3']]])if(item[key]!=null){if(!values.includes(item[key]))throw Error('Thiết lập '+key+' của mục '+(index+1)+' không hợp lệ.');result[key]=item[key];}
    if(item.khanh_steps!=null){if(![16,32].includes(item.khanh_steps))throw Error('KhanhTTS hỗ trợ 16 hoặc 32 bước.');result.khanh_steps=item.khanh_steps;}
    if(item.speech_speed!=null){if(typeof item.speech_speed!=='number'||!Number.isFinite(item.speech_speed)||item.speech_speed<.5||item.speech_speed>2)throw Error('Tốc độ đọc phải từ 0,5 đến 2.');result.speech_speed=item.speech_speed;}
    if(item.speech_reference_text!=null){if(typeof item.speech_reference_text!=='string'||!item.speech_reference_text.trim()||item.speech_reference_text.length>10000)throw Error('Lời mẫu tham chiếu không hợp lệ.');result.speech_reference_text=item.speech_reference_text.trim();}
    if(item.voice_id!=null){if(typeof item.voice_id!=='string'||!item.voice_id.trim()||item.voice_id.length>200)throw Error('Giọng đọc không hợp lệ.');result.voice_id=item.voice_id;}
    return result;
  }
  function parseImport(value, filename) {
    const clean = String(value).replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').trim();
    let items;
    if (/\.json$/i.test(filename || '')) {
      let parsed;try {parsed=JSON.parse(clean);} catch {throw Error('File JSON chưa đúng định dạng.');}
      items = Array.isArray(parsed) ? parsed : parsed?.items;
      if (!Array.isArray(items)) throw Error('JSON cần là một danh sách hoặc đối tượng có danh sách items.');
    } else if (/\.txt$/i.test(filename || '')) items = clean ? clean.split(/\n[\t ]*\n+/) : [];
    else throw Error('Chọn file TXT hoặc JSON.');
    if (!items.length) throw Error('File chưa có nội dung.');
    if (items.length > 100) throw Error('Mỗi lần nhập tối đa 100 video.');
    return items.map(normalizeItem);
  }
  // One raw .txt story per video: a short first line followed by a blank line is the post heading, not narration.
  function parseStoryFile(value, filename) {
    const base = String(filename||'').split('/').pop().split('\\').pop();
    if (/^(INDEX|all_cases.*)\.txt$/i.test(base)) return null;
    const clean = String(value).replace(/^﻿/,'').replace(/\r\n?/g,'\n').trim();
    if (!clean) return null;
    const match = clean.match(/^([^\n]{1,120})\n[\t ]*\n([\s\S]+)$/);
    return match ? {heading:match[1].trim(), text:match[2].trim()} : {heading:'', text:clean};
  }
  function pendingRequest(storage, payload, makeUUID, scope='', pinAutoDuration=false) {
    let identity = JSON.stringify(payload);
    let pending;try {pending=JSON.parse(storage.getItem(PENDING_KEY)||'null');}catch{}
    if(pinAutoDuration&&pending?.key&&(pending.scope||'')===scope){try{const previous=JSON.parse(pending.identity);const seconds=previous.defaults?.duration_seconds;if(Number.isFinite(seconds)&&seconds>0&&payload.defaults){const candidate={...payload,defaults:{...payload.defaults,duration_seconds:seconds}};if(JSON.stringify(candidate)===pending.identity)identity=pending.identity;}}catch{}}
    if (!pending || pending.identity !== identity || (pending.scope||'')!==scope || !pending.key) pending={identity,scope,key:(makeUUID||(()=>global.crypto.randomUUID()))()};
    storage.setItem(PENDING_KEY,JSON.stringify(pending));
    return pending;
  }
  function resolveScope(pathname, bridge) {
    const match = String(pathname).match(/^\/story-video\/projects\/([0-9a-f-]{36})\/production\/?$/i);
    if (match && uuidPattern.test(match[1])) return match[1];
    return bridge?.connected === true && bridge?.validated === true && uuidPattern.test(bridge.scope || '') ? bridge.scope : null;
  }
  async function discoverScope(pathname, read) {
    const current=resolveScope(pathname);if(current)return current;
    const data=await read('/api/connector/status');
    const ids=[...new Set((data.items||[]).map(item=>item.scope).filter(scope=>uuidPattern.test(scope||'')))];
    const results=await Promise.allSettled(ids.map(async scope=>{const status=await read('/api/connector/bridges/'+encodeURIComponent(scope)+'/status');const h=status.heartbeat||{};return status.bridge===scope&&status.ready===true&&h.connected===true&&h.fresh===true&&h.supported_build===true&&h.build==='videostudio-extension-0.3.0'?scope:null;}));
    const live=results.filter(result=>result.status==='fulfilled'&&result.value).map(result=>result.value);
    if(live.length>1)throw Error('Có nhiều phiên kết nối đang mở. Hãy mở trang tạo video của phiên bạn muốn dùng.');
    return live[0]||null;
  }
  async function scopeForTransport(pathname, transport, read) {return transport==='extension'?discoverScope(pathname,read):null;}
  function filterQuery(filters) {
    const query = new URLSearchParams();
    for (const [key,value] of Object.entries(filters)) if (value !== '' && value != null) query.set(key,String(value));
    return query.toString();
  }
  function schedulePayload(video, fields) {
    if (!video?.job_id || !video?.version_id || !(video.approved === true || video.review_state === 'approved')) throw Error('Hãy duyệt đúng bản video trước khi lên lịch.');
    if (!fields.channel_id || !fields.publish_at || !Number.isFinite(Date.parse(fields.publish_at))) throw Error('Chọn kênh và giờ đăng hợp lệ.');
    return {job_id:video.job_id,version_id:video.version_id,channel_id:fields.channel_id,title:video.title || '',publish_at:fields.publish_at,caption:fields.caption || '',...(fields.tags?.length?{tags:fields.tags}:{}),...(fields.ai_label===false?{ai_label:false}:{})};
  }
  const PUBLICATION_PLATFORMS = {youtube:'YouTube',facebook:'Facebook Page',tiktok:'TikTok',other:'Khác'};
  const postedReceiptKey = id => 'videostudio.posted-cleanup.v1.'+id;
  function httpsPostURL(value) {
    const raw=String(value||'').trim();if(!/^https:\/\//i.test(raw))return null;
    try{const url=new URL(raw);return url.protocol==='https:'&&url.hostname&&!url.username&&!url.password?url.href:null;}catch{return null;}
  }
  function localPublicationTime(now=new Date()) {return new Date(now.getTime()+7*3600000).toISOString().slice(0,16);}
  function postedCleanupPayload(video, fields) {return {confirm:true};}
  function postedCleanupRequest(storage, jobId, payload, makeUUID) {
    const key=postedReceiptKey(jobId);let saved;try{saved=JSON.parse(storage.getItem(key)||'null');}catch{}
    if(saved?.key&&typeof saved.identity==='string'){try{if(JSON.parse(saved.identity)?.confirm===true)return saved;}catch{}}
    const pending={key:(makeUUID||(()=>global.crypto.randomUUID()))(),identity:JSON.stringify(payload)};
    storage.setItem(key,JSON.stringify(pending));return pending;
  }
  function publicationSummary(entry) {
    const pending=entry.cleanup_state==='pending';
    return {title:entry.title||'Video đã đăng',platform:PUBLICATION_PLATFORMS[entry.platform]||'Khác',channel:entry.channel_name||'',url:httpsPostURL(entry.post_url),cleanup:pending?'Chờ dọn tệp':entry.cleanup_state==='completed'?'Đã xóa job/tệp':'Cần kiểm tra dọn tệp',pending};
  }
  const STAGE_LABELS = {plan:'Chuẩn bị câu chuyện',research:'Tìm hiểu nội dung',script:'Viết kịch bản',speech:'Tạo lời đọc',images:'Tạo hình ảnh',subtitles:'Chuẩn bị phụ đề',music:'Tạo nhạc',render:'Dựng video',verify:'Kiểm tra thành phẩm'};
  const KEPT_LABELS = {script:'Kịch bản',speech:'Lời đọc',images:'Hình ảnh',subtitles:'Phụ đề',music:'Nhạc',render:'Video đã dựng'};
  // Kể truyện runs the same stages with different meaning (no AI writing, no image generation).
  const STORY_STAGE_LABELS = {plan:'Chốt nội dung truyện',research:'Bỏ qua tìm hiểu',script:'Chia cụm đọc',speech:'Tạo lời đọc',images:'Chuẩn bị gameplay',subtitles:'Chuẩn bị phụ đề',music:'Bỏ qua nhạc',render:'Dựng video ngang/dọc',verify:'Kiểm tra và xuất tệp'};
  const STORY_KEPT_LABELS = {script:'Cụm đọc',speech:'Lời đọc',images:'Gameplay',subtitles:'Phụ đề',render:'Video đã dựng'};
  const isStory = item => (item?.job?.request||item?.request||{}).workflow_mode==='story_narration'||item?.style==='story';
  const labelsFor = item => isStory(item) ? STORY_STAGE_LABELS : STAGE_LABELS;
  const keptFor = item => isStory(item) ? STORY_KEPT_LABELS : KEPT_LABELS;
  const QUEUE_ACTIVE = ['running','dispatching','queued','retrying'], QUEUE_WAITING = ['pending','waiting'];
  const QUEUE_ATTENTION = ['failed','awaiting_visual_review','awaiting_flow_account'];
  const RERUN_FIELDS = ['voice_id','speech_batch_size','speech_engine','khanh_steps','speech_rhythm','speech_speed','speech_reference_text','duration_seconds','music_volume','pitch','quality_mode','image_provider','flow_batch_size','meta_batch_size','text_provider','edit_preset','references_enabled','captions_enabled','music_enabled','sfx_enabled','motion_mode'];
  const contentKey = item => String(item.content || '').replace(/\s+/g,' ').trim();
  // items arrive in run order. A failure whose story was queued again later is history, not work to do.
  function queueGroups(items) {
    const latest = new Map();
    for (const item of items) {const key=contentKey(item), current=latest.get(key);if(!current || (item.created||0) >= (current.created||0)) latest.set(key,item);}
    const groups = {active:[],waiting:[],attention:[],done:[]};
    for (const item of items) {
      const superseded = latest.get(contentKey(item)) !== item && !QUEUE_ACTIVE.includes(item.state) && !QUEUE_WAITING.includes(item.state);
      if (superseded) groups.done.push({...item,superseded:true});
      else if(item.job_id&&item.job?.state==='queued')groups.waiting.push(item);
      else if (QUEUE_ACTIVE.includes(item.state) && (item.job_id || item.state !== 'dispatching')) groups.active.push(item);
      else if (QUEUE_WAITING.includes(item.state) || item.state === 'dispatching') groups.waiting.push(item);
      else if (QUEUE_ATTENTION.includes(item.state)) groups.attention.push(item);
      else groups.done.push(item);
    }
    groups.done.sort((a,b)=>(b.updated||b.created||0)-(a.updated||a.created||0));
    return groups;
  }
  function explainQueueError(item) {
    const job = item.job || {}, message = String(item.message || job.error || ''), stage = job.stage;
    const STAGE_LABELS = labelsFor(item), KEPT_LABELS = keptFor(item);
    const rules = [
      [/Gemini/i, 'Gemini không phản hồi đúng cách. Chạy lại bằng ChatGPT.', 'chatgpt'],
      [/delivery_indeterminate/, 'Không chắc ChatGPT đã nhận câu hỏi. Xem tab ChatGPT trong Chrome riêng rồi bấm Thử lại; tool không tự gửi lại để tránh trùng.', 'retry'],
      [/Flow/, 'Google Flow không tạo được ảnh. Chạy lại bằng ComfyUI.', 'comfy'],
      [/browser_unavailable|connector scope|Chrome|CDP/i, 'Chrome riêng chưa sẵn sàng. Kiểm tra Chrome riêng rồi thử lại.', 'retry'],
      [/Service Unavailable|actively refused|WinError|ECONNREFUSED|timed? ?out|Comfy/i, stage === 'images' ? 'ComfyUI không phản hồi. Thử lại khi ComfyUI đã chạy.' : 'Dịch vụ tạm không phản hồi. Thử lại sau ít phút.', 'retry'],
      [/caption area|Utterance exceeds/i, 'Có câu quá dài cho phụ đề. Mở chi tiết video để tách câu rồi thử lại.', 'open'],
      [/naturally (fit|match)|Natural-duration/i, 'Lời đọc không khớp thời lượng đã chọn. Mở chi tiết video để sửa nội dung hoặc thời lượng.', 'open'],
      [/retry budget exhausted|Invalid .*(plan|storyboard)/i, 'Kịch bản chưa qua kiểm tra chất lượng sau nhiều lần viết lại. Thử lại để viết lại.', 'retry'],
      [/Không đọc được nguồn/, 'Không đọc được nguồn tham khảo. Thử lại sau ít phút.', 'retry'],
      [/Silent or clipped audio/i, 'Âm thanh bị câm hoặc rè. Thử lại để tạo lại.', 'retry'],
    ];
    const rule = rules.find(([pattern]) => pattern.test(message));
    const text = rule ? rule[1] : isStory(item) && message ? message : (item.state === 'awaiting_flow_account' ? 'Đang chờ đổi tài khoản tạo ảnh.' : 'Lỗi ở bước '+(STAGE_LABELS[stage] || 'xử lý').toLocaleLowerCase('vi')+'. Thử lại để chạy tiếp.');
    const action = rule ? rule[2] : 'retry';
    const done = Object.keys(KEPT_LABELS).filter(key => key in (job.checkpoints || {})).map(key => KEPT_LABELS[key]);
    const kept = action === 'retry' || action === 'open' ? (done.length ? 'Đã giữ: '+done.join(', ')+'. ' : '')+(stage ? 'Thử lại sẽ chạy tiếp từ bước '+STAGE_LABELS[stage]+'.' : '') : 'Chạy lại từ đầu với cài đặt mới.';
    return {text, action, kept, detail:message};
  }
  // Measured on finished user scripts: Vietnamese narration reads about 4.2 syllables per second.
  const READING_SYLLABLES_PER_SECOND = 4.2;
  const readingProfiles=new Map();
  function setVoiceProfiles(voices) {for(const voice of voices||[])if(voice?.id&&voice.reading_profile)readingProfiles.set(voice.id,voice.reading_profile);}
  function voiceRate(voice,style) {const profile=readingProfiles.get(voice);const rate=Number(profile?.syllables_per_second);return (Number.isFinite(rate)&&rate>=.5&&rate<=12?rate:READING_SYLLABLES_PER_SECOND)*(style==='meme'?1.15:1);}
  function estimateNarrationSeconds(text,voice,style) {const words=(String(text||'').match(/\S+/g)||[]).length;return words?Math.max(5,Math.ceil(words/voiceRate(voice,style))):0;}
  function textMetrics(text) {text=String(text||'');return {words:(text.match(/\S+/g)||[]).length,characters:Array.from(text).length};}
  function autoDuration(style, inputMode) {return style !== 'meme' && inputMode === 'script';}
  function rowAutoDuration(row) {return row.duration_mode==='auto'||(row.duration_mode!=='manual'&&autoDuration(row.style,row.input));}
  function durationForRow(row) {if(Number.isFinite(row.submitted_duration_seconds)&&row.submitted_duration_seconds>0)return row.submitted_duration_seconds;return rowAutoDuration(row)?Math.max(5,estimateNarrationSeconds(row.text,row.voice,row.style)/(Number(row.speech_speed)||1)):Number(row.seconds)*Number(row.unit);}
  function durationText(seconds) {return seconds >= 90 ? Math.round(seconds/60)+' phút' : Math.round(seconds)+' giây';}
  function rerunPayload(item, overrides) {
    const defaults = {};
    for (const key of RERUN_FIELDS) if (item.request && item.request[key] !== undefined) defaults[key] = item.request[key];
    return {project:item.project, style:item.style, input_mode:item.input_mode, defaults:{...defaults, ...overrides}, items:[{text:item.content, title:item.title}]};
  }
  async function collectDroppedFiles(transfer) {
    // Entry handles must be captured synchronously while the drop event is active.
    const entries=Array.from(transfer.items||[]).filter(item=>item.kind==='file').map(item=>item.webkitGetAsEntry?.()).filter(Boolean);
    if(!entries.length)return Array.from(transfer.files||[]);
    const files=[];
    async function visit(entry,parent='') {
      if(entry.isFile){const file=await new Promise((resolve,reject)=>entry.file(resolve,reject));if(/\.(txt|json)$/i.test(file.name)){const path=parent+file.name;files.push({name:file.name,webkitRelativePath:path,text:()=>file.text()});}return;}
      if(entry.isDirectory){const reader=entry.createReader();let batch;do{batch=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject));for(const child of batch)await visit(child,parent+entry.name+'/');}while(batch.length);}
    }
    for(const entry of entries)await visit(entry);
    return files;
  }
  function bindStoryDrop(target,importFiles,onError) {
    let depth=0;
    const hasFiles=event=>Array.from(event.dataTransfer?.types||[]).includes('Files')||event.dataTransfer?.files?.length>0;
    const reset=()=>{depth=0;target.classList.remove('studio-file-dragging');};
    target.addEventListener('dragenter',event=>{if(!hasFiles(event))return;event.preventDefault();depth++;target.classList.add('studio-file-dragging');});
    target.addEventListener('dragover',event=>{if(!hasFiles(event))return;event.preventDefault();event.dataTransfer.dropEffect='copy';});
    target.addEventListener('dragleave',event=>{if(depth&&--depth===0)reset();});
    target.addEventListener('drop',async event=>{if(!hasFiles(event))return;event.preventDefault();event.stopPropagation();reset();try{await importFiles(await collectDroppedFiles(event.dataTransfer));}catch(error){onError(error);}finally{reset();}});
  }
  function formatDriveRows(files) {
    const list=Array.isArray(files)?files.filter(f=>f&&f.name):[];
    const lower=f=>String(f.name||'').toLowerCase();
    const mp4s=list.filter(f=>lower(f).endsWith('.mp4'));
    const doc=mp4s.find(f=>/_doc\.mp4$/i.test(f.name))||mp4s.find(f=>!/_ngang\.mp4$/i.test(f.name))||null;
    const wide=mp4s.find(f=>/_ngang\.mp4$/i.test(f.name))||null;
    const pickSub=ext=>{
      const matches=list.filter(f=>lower(f).endsWith(ext));
      return matches.find(f=>!/_(?:doc|ngang)\.(?:srt|ass)$/i.test(f.name))
        || matches.find(f=>/_doc\.(?:srt|ass)$/i.test(f.name))
        || matches[0] || null;
    };
    const srt=pickSub('.srt'), ass=pickSub('.ass');
    const rows=[];
    if(doc)rows.push({label:'Tải bản dọc',file:doc,showDriveLink:true});
    if(wide&&wide!==doc)rows.push({label:'Tải bản ngang',file:wide,showDriveLink:true});
    if(srt)rows.push({label:'Tải sub srt',file:srt,showDriveLink:false});
    if(ass)rows.push({label:'Tải sub ass',file:ass,showDriveLink:false});
    return rows;
  }
  global.ContentStudio = {parseImport,pendingRequest,resolveScope,discoverScope,scopeForTransport,filterQuery,schedulePayload,postedCleanupPayload,postedCleanupRequest,httpsPostURL,localPublicationTime,publicationSummary,queueGroups,explainQueueError,rerunPayload,estimateNarrationSeconds,autoDuration,durationText,parseStoryFile,bindStoryDrop,collectDroppedFiles,setVoiceProfiles,durationForRow,textMetrics,formatDriveRows};
  if (typeof document === 'undefined') return;

  const $ = selector => document.querySelector(selector);
  const el = (tag, cls, value) => {const node=document.createElement(tag);if(cls)node.className=cls;if(value!=null)node.textContent=value;return node;};
  const button = (label, action, cls='secondary') => {const node=el('button',cls,label);node.type='button';node.onclick=action;return node;};
  const append = (node,...children) => {node.append(...children.filter(Boolean));return node;};
  const state = {page:'projects',batch:false,batchItems:[],batchRows:[],batchSubmitting:false,queue:null,libraryView:'videos',publication:{q:'',platform:'',page:1,page_size:10},library:{q:'',style:'',project:'',review_state:'',status:'',page:1,page_size:10},libraryData:null,storyBook:null,bookPage:1,bookPageSize:12,chapterPageSize:20,kindCounts:null,picking:false,picked:new Set(),channels:[],schedules:[],week:new Date(),scheduleView:'week',drawerFocus:null,request:0,loading:false};
  const labels = {pending:'Đang chờ',waiting:'Chờ điều kiện chạy',dispatching:'Đang chuẩn bị',queued:'Đang chờ',running:'Đang tạo',retrying:'Đang thử lại',completed:'Hoàn tất',succeeded:'Hoàn tất',failed:'Có lỗi',cancelled:'Đã hủy',skipped:'Đã bỏ qua',awaiting_visual_review:'Chờ duyệt hình',awaiting_flow_account:'Chờ tài khoản tạo ảnh',scheduled:'Đã lên lịch',blocked:'Cần kết nối',publishing:'Đang đăng',published:'Đã đăng',unknown:'Cần kiểm tra',draft:'Bản nháp'};
  const styleLabels = {news:'Tin tức',case:'Vụ án',meme:'Meme hài'};
  const filterStyleLabels = {...styleLabels,story:'Kể truyện'};
  const paths = {story:'M3 5c3-1 6-1 9 1v14c-3-2-6-2-9-1zm18 0c-3-1-6-1-9 1v14c3-2 6-2 9-1z',projects:'M3 6h7l2 2h9v12H3z',batch:'M4 8h12v12H4zm4-4h12v12M10 11v6m-3-3h6',queue:'m3 7 9-5 9 5-9 5zm0 5 9 5 9-5m-18 5 9 5 9-5',library:'M3 4h18v16H3zm7 5 6 3-6 3z',calendar:'M4 5h16v16H4zm0 5h16M8 2v6m8-6v6',resources:'M3 4h18v16H3zm0 12 6-6 5 5 3-3 4 4M15 8h.01',assistant:'M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8zM19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9zM5 16l.7 1.3L7 18l-1.3.7L5 20l-.7-1.3L3 18l1.3-.7z',settings:'m9 3 1-2h4l1 2 3 2 2 1v4l-2 1-2 3-1 2h-4l-1-2-3-2-2-1V7l2-1zm3 5a4 4 0 1 0 0 8 4 4 0 0 0 0-8'};
  function icon(name) {const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.6');svg.setAttribute('stroke-linecap','round');svg.setAttribute('stroke-linejoin','round');svg.setAttribute('aria-hidden','true');const p=document.createElementNS(svg.namespaceURI,'path');p.setAttribute('d',paths[name]);svg.append(p);return svg;}
  function localURL(value) {try {const u=new URL(value,location.href);return u.origin===location.origin ? u.href : null;} catch {return null;}}
  async function request(path, options={}, timeoutMs=60000) {
    const response=await fetch(path,{...options,headers:{'Content-Type':'application/json',...options.headers},signal:AbortSignal.timeout(timeoutMs)});
    const data=await response.json().catch(()=>({detail:'Không đọc được phản hồi. Hãy thử lại.'}));
    if(!response.ok){let detail=data.detail??data.message??data.error;const error=Error(typeof detail==='string'?detail:'Không thể thực hiện thao tác này ('+response.status+').');error.status=response.status;throw error;}
    return data;
  }
  async function postedCleanupWithRecovery(id, pending, progress) {
    const path='/api/jobs/'+encodeURIComponent(id)+'/posted-cleanup',headers={'Idempotency-Key':pending.key},deadline=Date.now()+180000;
    const uncertain=error=>['TimeoutError','AbortError','TypeError'].includes(error.name)||(error.status>=500&&error.status<600);
    for(let attempt=0;attempt<3&&Date.now()<deadline;attempt++){
      try{
        // Reserve time to read the receipt even when the final POST loses its response.
        return await request(path,{method:'POST',headers,body:pending.identity},Math.max(1,Math.min(60000,deadline-Date.now()-5000)));
      }catch(error){if(!uncertain(error))throw error;}
      progress('Đang kiểm tra kết quả đã lưu; yêu cầu của bạn vẫn được giữ nguyên.');
      if(Date.now()<deadline){
        try{
          const result=await request(path,{method:'GET',headers},Math.max(1,Math.min(5000,deadline-Date.now())));
          if(result.ok===true&&result.entry?.id)return result;
        }catch{/* An unavailable receipt check does not change the frozen request. */}
      }
      if(attempt<2&&deadline-Date.now()>1000){
        progress('Đang thử lại yêu cầu đã lưu, vui lòng chờ…');
        await new Promise(resolve=>setTimeout(resolve,1000));
      }else break;
    }
    throw Error('Chưa xác nhận được kết quả. Yêu cầu đã được lưu; hãy thử lại để kiểm tra cùng yêu cầu.');
  }
  function toast(message) {let node=$('#studioToast');if(!node){node=el('div','studio-toast');node.id='studioToast';node.setAttribute('role','status');document.body.append(node);}node.textContent=message;node.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>node.hidden=true,6000);}
  function pageHeader(title, description, action) {const root=el('div','studio-page-header');const heading=append(el('div'),el('h2','',title),el('p','',description));append(root,heading,action);return root;}
  function empty(title, description, action) {return append(el('div','studio-empty'),el('strong','',title),el('p','',description),action);}
  function errorNode(root,error) {const node=el('p','studio-error',error.message || String(error));node.setAttribute('role','alert');root.replaceChildren(node,button('Thử lại',()=>refreshPage()));}
  function stateBadge(value) {return el('span','studio-state '+value,labels[value] || value || 'Chưa có trạng thái');}
  function prettyDate(value) {if(!value)return '';const date=new Date(typeof value==='number'?value*1000:value);return Number.isFinite(date.getTime())?date.toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'';}

  function installGlobalStoryDrop() {
    bindStoryDrop(document.body,async files=>{navigate('batch',false);loadBatchPage();await global.ContentStudio.importStoryFiles(files);},error=>{const status=$('#studioBatchStatus');if(status)status.textContent=error.message;else toast(error.message);});
  }
  function installShell() {
    document.body.classList.add('studio-ready');
    const sidebar=el('aside','studio-sidebar');sidebar.setAttribute('aria-label','Điều hướng chính');
    const brand=append(el('a','studio-brand'),el('span','studio-brand-mark','▶'),el('span','','VideoStudio'));brand.href='/';sidebar.append(brand);
    const nav=el('nav','studio-nav');
    for(const [name,label] of [['batch','Tạo video'],['story','Kể truyện'],['queue','Hàng đợi'],['library','Kho video'],['calendar','Lịch đăng'],['assistant','Trợ lý AI'],['resources','Kho tài nguyên'],['settings','Cài đặt']]) {
      const node=name==='resources'?el('a'):button('',()=>navigate(name),'');node.dataset.studioNav=name;
      if(name==='resources')node.href='/resources';append(node,icon(name),el('span','',label));nav.append(node);
    }
    sidebar.append(nav);const footer=el('div','studio-sidebar-footer');footer.append(el('p','notice','Không gian sáng tạo của bạn'));sidebar.append(footer);document.body.prepend(sidebar);
    const header=$('main>header');header.classList.add('studio-topbar');$('#globalRefresh').textContent='Làm mới';
    const system=button('',()=>navigate('settings'),'secondary studio-system-button');system.id='studioSystem';append(system,el('span','studio-system-dot'),el('span','','Kết nối & hệ thống'));header.querySelector('.row').prepend(system);
    for(const name of ['batch','story','queue','library','calendar','assistant','settings','details']) {const view=el('section','studio-view');view.id='studio-'+name;view.hidden=true;$('main').append(view);}
    const existingGlobalRefresh=$('#globalRefresh').onclick;$('#globalRefresh').onclick=()=>{existingGlobalRefresh?.();if(state.page==='details')state.details?.refresh(true);else refreshPage();};
    // Top-level function declarations are shared with the existing classic script.
    global.openProject=function(name,jobId=null){state.detailReturn=state.page==='queue'?'queue':'library';if(jobId&&global.StudioDetails){state.detailJobId=jobId;navigate('details',false);state.details?.destroy?.();state.details=global.StudioDetails.open($('#studio-details'),{jobId,request,onBack:()=>navigate(state.detailReturn),toast,openEditWorkspace:id=>global.openOptionalWorkspace?.(id)});return;}navigate('library');};
    installSettings();
    const requested=new URLSearchParams(location.search).get('view');
    const initial=requested==='videos'?'library':requested;
    navigate(['batch','story','queue','library','calendar','assistant','settings'].includes(initial)?initial:'batch',true);
    let ticks=0;setInterval(()=>{if(!document.hidden&&['queue','calendar','details'].includes(state.page)&&!state.loading)refreshPage();updateSystemIndicator();if(!document.hidden&&++ticks%4===0)refreshQueueBadge();},5000);refreshQueueBadge();
    installGlobalStoryDrop();
    updateSystemIndicator();initializeConnection();loadReadingProfiles();
  }
  let readingProfilesLoaded=0,readingProfilesRequest=null;
  async function loadReadingProfiles() {if(readingProfilesRequest||Date.now()-readingProfilesLoaded<60000)return readingProfilesRequest;readingProfilesRequest=(async()=>{try{const data=await request('/api/voices');const catalog=data.voices||data.items||[];setVoiceProfiles(catalog);state.voiceCatalog=catalog;state.voiceList=catalog.map(v=>[v.id,(v.name??v.label??v.id)+(v.available===false?' (không khả dụng)':'')]);readingProfilesLoaded=Date.now();renderBatchRows();}catch{/* A labelled fallback keeps video creation available if timing metadata cannot load. */}finally{readingProfilesRequest=null;}})();return readingProfilesRequest;}
  function navigate(name, reload=true) {
    if(name==='projects')name='library';  // the old project pages are gone
    if(state.page==='batch')state.createController?.save();
    if(state.page==='story'&&name!=='story')state.storyController?.save?.();
    state.details?.setVisible?.(name==='details');
    state.page=name;globalThis.AssistantWorkspace?.onRouteChange?.(name);
    for(const view of document.querySelectorAll('.studio-view'))view.hidden=view.id!=='studio-'+name;
    for(const node of document.querySelectorAll('[data-studio-nav]')) {if(node.dataset.studioNav===(name==='details'?(state.detailReturn||'library'):name))node.setAttribute('aria-current','page');else node.removeAttribute('aria-current');}
    const view=$('#studio-'+name);if(reload&&view&&!view.children.length)view.replaceChildren(el('div','studio-loading','Đang tải…'));
    if(reload)refreshPage();
  }
  async function refreshPage() {if(state.loading){state.refreshPending=true;return;}state.loading=true;const page=state.page;try {if(page==='batch')loadBatchPage();if(page==='story')loadStoryPage();if(page==='queue')await loadQueue();if(page==='details')await state.details?.refresh();if(page==='library')await loadLibrary();if(page==='calendar')await loadCalendar();if(page==='assistant')await globalThis.AssistantWorkspace?.loadPage?.($('#studio-assistant'));if(page==='settings')await loadChannels($('#studioSettingsChannels'));}finally{state.loading=false;if(state.refreshPending||state.page!==page){state.refreshPending=false;await refreshPage();}}}
  async function factoryScope() {
    const health=await request('/api/health');
    if(health.text_transport!=='extension')return null;
    const scope=await scopeForTransport(location.pathname,health.text_transport,request);
    if(!scope)throw Error('Chưa có phiên kết nối sẵn sàng. Mở bảng kết nối, chọn Bắt đầu và kiểm tra kết nối trước khi tạo video.');
    global.selectStudioConnectorScope?.(scope);return scope;
  }
  async function initializeConnection() {try{await factoryScope();}catch(error){$('#connectorStatus').textContent=error.message;}}
  function updateSystemIndicator() {const checks=$('#checks');const ready=checks?.querySelectorAll('.error').length===0&&checks?.querySelector('.pass');$('#studioSystem .studio-system-dot')?.classList.toggle('ready',!!ready);}

  function estimateNote(voice) {return readingProfiles.get(voice)?.source&&readingProfiles.get(voice).source!=='default'?'theo giọng đã đo':'ước tính chung · giọng chưa đủ dữ liệu';}

  // ---- Tạo video: one or more rows, each with its own settings and internal project.
  const inputLabels = {idea:'Phát triển ý tưởng',script:'Đã có kịch bản'};
  // The voice catalog for Tạo video rows (loaded with the reading profiles); unavailable voices stay listed, marked.
  function voiceOptions() {return state.voiceList||[];}
  function defaultVoice() {const list=state.voiceCatalog||[];return (list.find(v=>v.available!==false&&/trúc\s*ly/i.test(String(v.name??v.label??v.id)))||list.find(v=>v.available!==false))?.id||'';}
  let voicePreviewPlayer;
  async function previewVoice(id) {try{const data=await request('/api/voices');const voice=(data.voices||data.items||[]).find(v=>v.id===id);const url=voice?.sample_url&&localURL(voice.sample_url);if(!url){toast('Giọng này chưa có mẫu nghe. Mở Kho tài nguyên → Giọng đọc để tạo bản thử riêng.');return;}voicePreviewPlayer?.pause();voicePreviewPlayer=new Audio(url);await voicePreviewPlayer.play();}catch(error){toast(error.message||'Chưa phát được mẫu giọng.');}}
  // Per-viewer convenience: start new rows with the style, source and voice used last time.
  function rememberedRow() {try{return JSON.parse(localStorage.getItem('videostudio.batch.last')||'{}')||{};}catch{return {};}}
  function rememberRow(row) {state.createController?.rememberSettings(row);try{localStorage.setItem('videostudio.batch.last',JSON.stringify(global.StudioCreate?global.StudioCreate.settingsOf(row):{style:row.style,input:row.input,voice:row.voice,image_provider:row.image_provider,speech_batch_size:row.speech_batch_size??256}));}catch{}}
  function newBatchRow(base={}) {const last=state.batchRows.at(-1)||state.createController?.common||rememberedRow();if(global.StudioCreate)return global.StudioCreate.createRow({...last,voice:last.voice||defaultVoice()||voiceOptions()[0]?.[0]||''},base,(text,voice,style,row)=>estimateNarrationSeconds(text,voice,style)/(Number(row?.speech_speed)||1));return {key:global.crypto.randomUUID(),title:'',text:'',style:last.style||'case',input:last.input||'idea',voice:last.voice||defaultVoice()||voiceOptions()[0]?.[0]||'',image_provider:last.image_provider||'comfy',speech_batch_size:last.speech_batch_size??256,seconds:last.seconds||60,unit:last.unit||'1',uncertain:false,error:'',...base};}
  function touchRow(row) {row.error='';if(!row.uncertain){row.key=global.crypto.randomUUID();delete row.submitted_duration_seconds;}}
  function selectNode(options,value,label,onchange) {const node=el('select');node.setAttribute('aria-label',label);for(const [v,text] of options){const o=el('option','',text);o.value=v;node.append(o);}node.value=value;if(node.value!==value&&options.length)node.value=options[0][0];node.onchange=()=>onchange(node.value);return node;}
  function batchRowNode(row,index) {
    const node=el('article','studio-batch-row');if(row.error)node.classList.add('has-error');
    const head=el('div','studio-batch-row-head');const number=el('span','studio-batch-index',String(index+1).padStart(2,'0'));
    const title=el('input');title.type='text';title.maxLength=200;title.value=row.title;title.placeholder='Tên video (để trống: AI tự đặt)';title.setAttribute('aria-label','Tên video '+(index+1));title.oninput=()=>{row.title=title.value;touchRow(row);};
    const copy=button('Nhân bản',()=>{state.batchRows.splice(index+1,0,newBatchRow({...row,key:global.crypto.randomUUID(),title:row.title?row.title+' (2)':'',uncertain:false,error:'',submitted_duration_seconds:undefined}));renderBatchRows();});copy.setAttribute('aria-label','Nhân bản video '+(index+1));
    const remove=button('×',()=>{state.batchRows.splice(index,1);renderBatchRows();});remove.setAttribute('aria-label','Xóa video '+(index+1));
    append(head,number,title,copy,remove);
    const settings=el('div','studio-batch-settings');
    const field=(label,control)=>append(el('label'),el('span','',label),control);
    const style=selectNode(Object.entries(styleLabels),row.style,'Phong cách video '+(index+1),v=>{row.style=v;touchRow(row);syncDuration();syncImage();});
    const input=selectNode(Object.entries(inputLabels),row.input,'Nguồn nội dung video '+(index+1),v=>{row.input=v;touchRow(row);area.placeholder=placeholder();syncDuration();});
    const voices=voiceOptions();if(voices.length&&!voices.some(([v])=>v===row.voice))row.voice=defaultVoice()||voices[0][0];
    const voice=selectNode(voices.length?voices:[['','Đang tải giọng…']],row.voice,'Giọng đọc video '+(index+1),v=>{row.voice=v;touchRow(row);syncDuration();});
    // The voice list loads after the page; refresh the rows once it is there.
    voice.onfocus=()=>{if(!voices.length&&voiceOptions().length)renderBatchRows();};
    const image=selectNode([['comfy','ComfyUI'],['flow','Google Flow'],['chatgpt','ChatGPT'],['meta','Meta AI']],row.image_provider||'comfy','Dịch vụ tạo ảnh video '+(index+1),value=>{row.image_provider=value;touchRow(row);});
    const speechBatch=el('input');speechBatch.type='number';speechBatch.min='1';speechBatch.max='512';speechBatch.step='1';speechBatch.value=String(row.speech_batch_size??256);speechBatch.setAttribute('aria-label','Batch giọng đọc video '+(index+1));speechBatch.oninput=()=>{row.speech_batch_size=speechBatch.value;touchRow(row);};
    const imageNote=el('small','notice','Meme dùng kho asset có sẵn.');
    const syncImage=()=>{image.disabled=row.style==='meme';imageNote.hidden=row.style!=='meme';};syncImage();
    const seconds=el('input');seconds.type='number';seconds.min='0.1';seconds.step='0.1';seconds.value=row.seconds;seconds.setAttribute('aria-label','Độ dài video '+(index+1));seconds.oninput=()=>{row.seconds=seconds.value;touchRow(row);};
    const unit=selectNode([['1','giây'],['60','phút']],row.unit,'Đơn vị độ dài video '+(index+1),v=>{row.unit=v;touchRow(row);});
    const manual=append(el('div','studio-batch-duration'),seconds,unit),estimate=el('span','studio-batch-estimate');
    const durationMode=selectNode([['auto','Tự tính theo giọng'],['manual','Tự nhập thời lượng']],rowAutoDuration(row)?'auto':'manual','Cách tính thời lượng video '+(index+1),value=>{row.duration_mode=value;touchRow(row);syncDuration();});
    const syncDuration=()=>{const auto=rowAutoDuration(row),value=auto?durationForRow(row):estimateNarrationSeconds(row.text,row.voice,row.style);durationMode.hidden=row.input!=='script';durationMode.value=auto?'auto':'manual';manual.hidden=auto;estimate.hidden=row.input!=='script';estimate.textContent=value?'≈ '+durationText(value)+' ('+estimateNote(row.voice)+')':'Tự tính khi có kịch bản';};
    append(settings,field('Phong cách',style),field('Nguồn nội dung',input),field('Giọng đọc',voice),field('Tạo ảnh bằng',append(el('div'),image,imageNote)),field('Batch giọng đọc (câu/lượt)',speechBatch),field('Độ dài',append(el('div','studio-duration-choice'),durationMode,manual,estimate)));
    const placeholder=()=>row.input==='script'?'Dán lời đọc của video, mỗi dòng là một câu.':'Nhập ý tưởng hoặc câu chuyện…';
    const count=el('small','studio-text-count');count.setAttribute('aria-live','polite');
    const syncCount=()=>{const metrics=textMetrics(row.text);count.textContent=metrics.words.toLocaleString('vi-VN')+' từ · '+metrics.characters.toLocaleString('vi-VN')+' ký tự';};
    const area=el('textarea');area.value=row.text;area.maxLength=100000;area.placeholder=placeholder();area.setAttribute('aria-label','Nội dung video '+(index+1));area.oninput=()=>{row.text=area.value;touchRow(row);syncDuration();syncCount();};syncDuration();syncCount();
    append(node,head,settings,area,count);if(row.error){const error=el('p','studio-error',row.error);error.setAttribute('role','alert');node.append(error);}
    return node;
  }
  function renderBatchRows() {if(state.createController)return state.createController.refresh();const list=$('#studioBatchList');if(!list)return;list.replaceChildren(...state.batchRows.map(batchRowNode));
    $('#studioBatchSubmit').textContent=state.batchRows.length?'Thêm '+state.batchRows.length+' video vào hàng đợi':'Thêm video vào hàng đợi';$('#studioBatchSubmit').disabled=!state.batchRows.length||state.batchSubmitting;}
  // A row without its own music level gets 35%, the default of the create form this page replaced.
  function batchPayload(row) {
    const text=row.text.trim();if(!text)throw Error('Chưa có nội dung.');if(!row.voice)throw Error('Chọn giọng đọc.');
    const duration=durationForRow(row);if(!Number.isFinite(duration)||duration<=0)throw Error('Nhập độ dài hợp lệ.');
    const speechSize=Number(row.speech_batch_size??256);if(!Number.isInteger(speechSize)||speechSize<1||speechSize>512)throw Error('Batch giọng đọc phải là số nguyên từ 1 đến 512.');
    const name=(row.title.trim()||text.split('\n')[0]).slice(0,80).trim();
    const provider=row.style==='meme'?'comfy':(row.image_provider||'comfy');
    const defaults={duration_seconds:duration,voice_id:row.voice,speech_batch_size:speechSize,speech_engine:row.speech_engine||'vieneu',khanh_steps:Number(row.khanh_steps||32),speech_rhythm:row.speech_rhythm||'natural',speech_speed:Number(row.speech_speed)||1,...(row.speech_reference_text?{speech_reference_text:row.speech_reference_text}:{}),text_provider:row.text_provider||'chatgpt',image_provider:provider,flow_batch_size:provider==='flow'?Number(row.flow_batch_size??1):1,...(provider==='meta'?{meta_batch_size:Number(row.meta_batch_size??8)}:{}),music_volume:row.style==='meme'?0:(row.music_volume??0.35),pitch:row.pitch??0,quality_mode:row.quality_mode||'quick',...(row.style!=='meme'&&row.motion_mode==='h3'?{motion_mode:'h3'}:{})};
    for(const field of ['edit_preset','references_enabled','captions_enabled','music_enabled','sfx_enabled'])if(row[field]!=null)defaults[field]=row[field];
    return {project:name,style:row.style,input_mode:row.input,defaults,items:[{text,title:name}],...(row.title.trim()?{}:{auto_name:true})};
  }
  async function submitBatch() {
    if(state.batchSubmitting)return;const status=$('#studioBatchStatus');status.textContent='';
    for(const row of state.batchRows){try{batchPayload(row);row.error='';}catch(error){row.error=error.message;}}
    if(state.batchRows.some(row=>row.error)){renderBatchRows();status.textContent='Sửa các video đang báo lỗi trước khi thêm.';return;}
    state.batchSubmitting=true;renderBatchRows();let added=0;
    try{
      const scope=await factoryScope();
      // One request per video, in order: each video becomes its own project and the queue keeps this order.
      while(state.batchRows.length){const row=state.batchRows[0];status.textContent='Đang thêm video '+(added+1)+'…';
        try{row.submitted_duration_seconds=durationForRow(row);await request('/api/factory/batches',{method:'POST',headers:{'Idempotency-Key':row.key,...(scope?{'X-Connector-Scope':scope}:{})},body:JSON.stringify(batchPayload(row))});rememberRow(row);state.batchRows.shift();added++;}
        catch(error){row.uncertain=error instanceof TypeError||['TimeoutError','AbortError'].includes(error.name);row.error=row.uncertain?'Mất kết nối khi gửi; bấm thêm lại để tiếp tục (không bị tạo trùng).':error.message;break;}}
    }catch(error){status.textContent=error.message;}
    finally{state.batchSubmitting=false;renderBatchRows();}
    if(added)toast('Đã thêm '+added+' video vào hàng đợi.');
    if(!state.batchRows.length&&added){state.batchRows=[newBatchRow()];renderBatchRows();navigate('queue');}
    else if(added)status.textContent='Đã thêm '+added+' video; các video còn lại bên dưới chưa được thêm.';
  }
  async function addStoryFiles(files) {
    const MAX=100;files=files.filter(f=>/\.(txt|json)$/i.test(f.name)).sort((a,b)=>(a.webkitRelativePath||a.name).localeCompare(b.webkitRelativePath||b.name,'vi',{numeric:true}));
    if(!files.length)throw Error('Không có file .txt hoặc .json nào.');
    const blank=state.batchRows.length===1&&!state.batchRows[0].text.trim()&&!state.batchRows[0].title.trim();if(blank)state.batchRows=[];
    let added=0,skipped=0;
    for(const f of files){if(added>=MAX)break;
      if(/\.json$/i.test(f.name)){for(const item of parseImport(await f.text(),f.name)){if(added>=MAX)break;const row=newBatchRow({text:item.text,title:item.title||''});if(item.style)row.style=item.style;if(item.input_mode)row.input=item.input_mode;if(item.image_provider)row.image_provider=item.image_provider;if(item.speech_batch_size!=null)row.speech_batch_size=item.speech_batch_size;if(item.voice_id&&item.voice_id!==row.voice&&!item.speech_reference_text)delete row.speech_reference_text;if(item.voice_id)row.voice=item.voice_id;for(const field of ['speech_engine','khanh_steps','speech_rhythm','speech_speed','speech_reference_text'])if(item[field]!=null)row[field]=item[field];if(item.duration_seconds){row.seconds=item.duration_seconds;row.unit='1';row.duration_mode='manual';}state.batchRows.push(row);added++;}continue;}
      const story=parseStoryFile(await f.text(),f.name);if(!story){skipped++;continue;}
      const row=newBatchRow({text:story.text,title:''});row.input='script';state.batchRows.push(row);added++;}
    if(!state.batchRows.length)state.batchRows=[newBatchRow()];
    renderBatchRows();
    const rest=files.length-added-skipped;
    toast('Đã thêm '+added+' video'+(skipped?', bỏ qua '+skipped+' file trống/mục lục':'')+(rest>0?'. Mỗi lần tối đa '+MAX+' video; chọn tiếp phần còn lại sau.':'.'));
  }
  function loadStoryPage() {
    const root=$('#studio-story');
    if(!global.StoryWorkspace){root.replaceChildren(el('p','studio-error','Chưa tải được màn Kể truyện. Tải lại trang.'));return;}
    if(state.storyController)return state.storyController.refresh();
    state.storyController=global.StoryWorkspace.mount(root,{toast,openQueue:()=>navigate('queue')});
  }
  // ---- Tạo video từ bài Facebook: paste a link; the dedicated Chrome reads the post, ChatGPT looks at its text and
  // pictures and writes the idea, which joins the queue with this page's settings (voice, pictures, engine).
  function socialBox() {
    const box=el('section','sc-panel studio-social');
    const input=el('input');input.type='url';input.placeholder='Dán link bài Facebook (https://www.facebook.com/…)';input.setAttribute('aria-label','Link bài Facebook');
    const minutes=selectNode([['1','khoảng 1 phút'],['2','khoảng 2 phút'],['3','khoảng 3 phút'],['5','khoảng 5 phút'],['8','khoảng 8 phút'],['10','khoảng 10 phút']],'3','Độ dài video',()=>{});
    const list=el('div','studio-social-list');
    const go=button('Tạo video từ bài này',async()=>{
      const url=input.value.trim();if(!url){toast('Dán link bài Facebook trước.');return;}
      try{
        const row={...newBatchRow(),text:'(bài Facebook)',title:'',input:'idea',style:'news',duration_mode:'manual',seconds:Number(minutes.value),unit:'60'};
        const {items,input_mode,auto_name,...batch}=batchPayload(row);
        const scope=await factoryScope();go.disabled=true;
        await request('/api/social/imports',{method:'POST',headers:scope?{'X-Connector-Scope':scope}:{},body:JSON.stringify({url,batch})});
        input.value='';toast('Đã nhận link. Tool đang đọc bài; xong sẽ tự vào Hàng đợi.');await drawSocial(list);
      }catch(error){toast(error.message);}finally{go.disabled=false;}
    },'');go.classList.add('studio-social-go');
    append(box,append(el('div','sc-panel-heading'),el('h2','','Tạo video từ bài Facebook'),el('span','sc-muted','Đọc bài trong Chrome riêng, ChatGPT phân tích chữ và ảnh rồi đưa vào hàng đợi')),
      append(el('div','studio-social-form'),input,minutes,go),
      el('p','sc-muted','Hình trong video là ảnh thật ChatGPT tìm trên mạng (cùng ảnh của bài), không vẽ; ảnh nào chưa ổn thì tải ảnh khác lên thay ở trang chi tiết video. Giọng đọc và bộ đọc lấy theo Thiết lập chung bên dưới. Video trong bài chỉ được chụp vài khung hình để phân tích, không dùng lại.'),list);
    drawSocial(list);
    return box;
  }
  async function drawSocial(list) {
    clearTimeout(state.socialTimer);
    let data;try{data=await request('/api/social/imports');}catch{return;}
    if(!list.isConnected&&state.page!=='batch')return;
    // Only what still needs the owner: posts being read and posts that failed. A finished post is already in Hàng đợi,
    // so it leaves this box (owner, 2026-11-30: "xử lý xong thì cũng biến mất đi").
    list.replaceChildren(...data.items.filter(item=>item.state!=='done').slice(0,6).map(item=>{
      const row=el('div','studio-social-item is-'+item.state);
      const facts=[item.author,item.characters?item.characters.toLocaleString('vi-VN')+' ký tự':'',item.pictures?item.pictures+' ảnh':'',item.frames?item.frames+' khung hình video':'',item.real_pictures!=null?(item.real_pictures>=3?item.real_pictures+' ảnh thật cho video':'ít ảnh thật, video sẽ vẽ ảnh'):''].filter(Boolean).join(' · ');
      append(row,append(el('div','studio-social-head'),el('strong','',item.title||item.url),el('span','studio-social-state',item.step)),
        facts?el('span','sc-muted',facts):null,item.error?el('p','studio-social-error',item.error):null,
        ['reading','analysing'].includes(item.state)?null:button('Xoá',async()=>{
          try{await request('/api/social/imports/'+encodeURIComponent(item.id),{method:'DELETE'});await drawSocial(list);}catch(error){toast(error.message);}},'secondary'));
      return row;}));
    if(data.items.some(item=>['queued','reading','analysing'].includes(item.state)))state.socialTimer=setTimeout(()=>{if(list.isConnected)drawSocial(list);},4000);
  }
  function loadBatchPage() {loadReadingProfiles();const root=$('#studio-batch');if(global.StudioCreate){if(state.createController)return state.createController.refresh();state.createController=global.StudioCreate.mount(root,{state,voiceOptions,estimateNarrationSeconds:(text,voice,style,row)=>estimateNarrationSeconds(text,voice,style)/(Number(row?.speech_speed)||1),durationText,textMetrics,styleLabels,importFiles:addStoryFiles,submit:submitBatch,toast,collectDroppedFiles,previewVoice});global.ContentStudio.importStoryFiles=files=>state.createController.importFiles(files);const heading=root.querySelector('.sc-heading');if(heading)heading.after(socialBox());else root.prepend(socialBox());return;}if(root.querySelector('[data-batch-page]'))return renderBatchRows();
    if(!state.batchRows.length)state.batchRows=[newBatchRow()];
    const page=el('div');page.dataset.batchPage='true';
    const tools=el('div','studio-batch-tools');
    const file=el('input');file.type='file';file.multiple=true;file.accept='.txt,.json,text/plain,application/json';file.id='studioBatchFile';file.hidden=true;
    const folder=el('input');folder.type='file';folder.multiple=true;const folderSupported='webkitdirectory' in folder;folder.webkitdirectory=true;folder.hidden=true;
    const importError=error=>{$('#studioBatchStatus').textContent=error.message;};
    let importQueue=Promise.resolve();
    const importFiles=files=>{const work=importQueue.catch(()=>{}).then(()=>{if(state.batchSubmitting)throw Error('Đang thêm video vào hàng đợi; chờ hoàn tất rồi thả file.');$('#studioBatchStatus').textContent='';return addStoryFiles(files);});importQueue=work;return work;};
    global.ContentStudio.importStoryFiles=importFiles;
    for(const input of [file,folder])input.onchange=async()=>{try{await importFiles([...input.files||[]]);}catch(error){importError(error);}finally{input.value='';}};
    const drop=button('Thả file / Bấm chọn',()=>file.click(),'secondary studio-file-drop');
    drop.setAttribute('aria-label','Kéo thả một hoặc nhiều file hoặc thư mục, hoặc bấm chọn file');
    drop.title='Thả một hoặc nhiều file TXT/JSON, hoặc cả thư mục. Bấm để chọn một/nhiều file.';
    const pickFolder=button('Chọn thư mục',()=>{if(folderSupported)folder.click();else{importError(Error('Trình duyệt này chưa hỗ trợ chọn thư mục. Hãy chọn một hoặc nhiều file.'));file.click();}});
    append(tools,drop,pickFolder,file,folder,el('p','notice','Thả file hoặc thư mục; trên điện thoại bấm chọn file/thư mục. Mỗi TXT là một video; nội dung hiện bên dưới để sửa trước khi xếp hàng.'));
    const list=el('div','studio-batch-list');list.id='studioBatchList';
    const footer=el('div','studio-batch-footer');const add=button('+ Thêm video',()=>{state.batchRows.push(newBatchRow());renderBatchRows();list.lastElementChild?.querySelector('textarea')?.focus();});
    const submit=button('Thêm video vào hàng đợi',submitBatch,'');submit.id='studioBatchSubmit';const status=el('p','notice');status.id='studioBatchStatus';status.setAttribute('role','status');
    append(footer,add,submit);
    append(page,pageHeader('Tạo video','Nhập một hoặc nhiều kịch bản. Mỗi video có cài đặt riêng; hàng đợi xử lý lần lượt theo thứ tự bên dưới.'),tools,list,footer,status);
    root.replaceChildren(page);renderBatchRows();
    // Voices load after the page; fill rows still showing "Đang tải giọng…" once they arrive.
  }

  async function renderNotify(card) {
    // Settings → Báo qua Telegram: the owner's own bot reports every activity of the tool, per group.
    let info;try{info=await request('/api/notify');}catch(error){card.replaceChildren(el('h3','','Báo qua Telegram'),el('p','studio-error',error.message));return;}
    const put=async(body,done)=>{try{await request('/api/notify',{method:'PUT',body:JSON.stringify(body)});if(done)toast(done);renderNotify(card);}catch(error){toast(error.message);renderNotify(card);}};
    const token=el('input');token.type='password';token.placeholder=info.has_token?'Đã lưu token (nhập lại để đổi)':'Token bot, dạng 123456789:ABC…';token.autocomplete='off';token.setAttribute('aria-label','Token bot Telegram');
    const saveToken=button('Lưu token',()=>put({token:token.value},'Đã lưu token.'),'');
    const chat=el('input');chat.placeholder='Chat ID, dạng 123456789';chat.value=info.chat||'';chat.autocomplete='off';chat.inputMode='numeric';chat.setAttribute('aria-label','Chat ID Telegram');
    const saveChat=button('Lưu chat ID',()=>put({chat:chat.value},'Đã lưu chat ID.'),'secondary');
    const detect=button('Lấy chat ID tự động',async()=>{try{await request('/api/notify/detect-chat',{method:'POST',body:'{}'});toast('Đã nhận chat ID.');renderNotify(card);}catch(error){toast(error.message);}},'secondary');
    const test=button('Gửi thử',async()=>{test.disabled=true;try{await request('/api/notify/test',{method:'POST',body:'{}'});toast('Đã gửi, xem Telegram trên điện thoại.');renderNotify(card);}catch(error){toast(error.message);}finally{test.disabled=false;}},'');
    test.disabled=!info.configured;
    const groups=el('div','studio-notify-groups');
    for(const group of info.groups||[])groups.append(stSwitch(group.on,group.label,group.hint,(value,input)=>{input.disabled=true;put({groups:{[group.key]:value}});}));
    const state=info.last_error?el('p','studio-error','Lần gửi gần nhất lỗi: '+info.last_error):el('p','notice',info.configured?'Đã kết nối, chat ID '+info.chat+'.'+(info.waiting?` Đang chờ gửi ${info.waiting} tin.`:''):(info.has_token?'Đã có token, còn thiếu chat ID.':'Chưa kết nối.'));
    card.replaceChildren(stHead('Báo qua Telegram',info.configured?(info.enabled?'Đang bật':'Đang tắt'):'Chưa kết nối',info.configured&&info.enabled&&!info.last_error?'ok':'warn'),
      el('p','notice','Tool nhắn vào Telegram mọi việc nó làm: video, biên tập truyện, đăng bài, Drive, khởi động lại, ChatGPT cần đăng nhập, ổ đầy. Tin dồn dập được gom lại cho đỡ ồn.'),
      append(el('details','st-help'),el('summary','','Cách lấy token và chat ID'),
        el('p','','1. Trong Telegram mở @BotFather, gửi /newbot, đặt tên và tên đăng nhập cho bot (kết thúc bằng bot). BotFather gửi lại token dạng 123456789:ABC…, dán vào ô Token rồi bấm Lưu token.'),
        el('p','','2. Mở bot vừa tạo, bấm Start hoặc nhắn một chữ bất kỳ, rồi bấm "Lấy chat ID tự động". Muốn tự nhập thì nhắn cho @userinfobot để biết chat ID của bạn.'),
        el('p','','3. Bấm Gửi thử. Tin "thông báo đã hoạt động" đến điện thoại là xong.')),
      append(el('div','studio-output-row'),token,saveToken),append(el('div','studio-output-row'),chat,saveChat),append(el('div','studio-drive-row'),detect,test),
      stSwitch(info.enabled,'Bật thông báo','Tắt thì tool không nhắn gì.',(value,input)=>{input.disabled=true;put({enabled:value});}),
      el('h4','studio-notify-title','Báo những việc nào'),groups,state);
  }
  function stHead(title,pill,tone){const head=el('div','st-head');head.append(el('h3','',title));if(pill)head.append(el('span','st-pill'+(tone?' is-'+tone:''),pill));return head;}
  function stSize(bytes){bytes=Math.max(0,Number(bytes)||0);return bytes>=2**30?(bytes/2**30).toFixed(2).replace('.',',')+' GB':bytes>=10*2**20?Math.round(bytes/2**20)+' MB':bytes>=2**20?(bytes/2**20).toFixed(1).replace('.',',')+' MB':Math.round(bytes/1024)+' KB';}
  function stWait(seconds){if(seconds==null)return '';const m=Math.round(seconds/60);return seconds<60?'còn dưới 1 phút':m<60?`còn khoảng ${m} phút`:`còn khoảng ${Math.floor(m/60)} giờ ${m%60} phút`;}
  function stBar(value,total,cls){const bar=el('div','st-bar'+(cls?' '+cls:''));const fill=el('span');fill.style.width=(total>0?Math.min(100,value/total*100):0).toFixed(1)+'%';bar.append(fill);bar.setAttribute('role','progressbar');bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax','100');bar.setAttribute('aria-valuenow',String(total>0?Math.round(value/total*100):0));return bar;}
  function stSwitch(checked,label,hint,onchange){const box=el('label','st-switch');const input=el('input');input.type='checkbox';input.checked=!!checked;input.onchange=()=>onchange(input.checked,input);append(box,input,el('span','st-knob'),append(el('span','st-switch-text'),el('strong','',label),hint?el('small','',hint):null));return box;}
  const drivePhases={scan:'Đang tìm video cần đưa lên',hash:'Đang tính mã kiểm tra',upload:'Đang tải lên',verify:'Đang so khớp với Drive',delete:'Đang xoá bản trên máy'};
  function renderDriveSync(panel,sync,info){
    // Live sync panel: overall bytes, the video and file in hand, step, speed and time left; then the last finished videos.
    const parts=[];
    if(sync?.running){
      const pct=sync.bytes_total>0?Math.min(100,Math.round(sync.bytes_done/sync.bytes_total*100)):0;
      parts.push(append(el('div','st-sync-top'),el('strong','','Đang đưa video lên Drive'),el('span','st-sync-pct',sync.phase==='scan'?'…':pct+'%')));
      parts.push(stBar(sync.bytes_done,sync.bytes_total,'is-main'));
      const facts=[sync.jobs_total?`Video ${Math.min(sync.jobs_done+1,sync.jobs_total)}/${sync.jobs_total}`:'',sync.bytes_total?`${stSize(sync.bytes_done)} / ${stSize(sync.bytes_total)}`:'',(sync.average||sync.speed)>1024?stSize(sync.average||sync.speed)+'/giây':'',stWait(sync.eta)].filter(Boolean);
      parts.push(el('p','st-sync-facts',facts.join(' · ')||drivePhases[sync.phase]||''));
      const file=sync.file;
      if(file){
        const box=el('div','st-sync-file');
        append(box,append(el('div','st-sync-step'),el('span','st-dot'),el('span','',(drivePhases[sync.phase]||'Đang xử lý')+(file.count>1?` · tệp ${file.index}/${file.count}`:''))),
          el('strong','st-sync-job',file.job||file.project),el('span','st-sync-name',file.name),
          stBar(file.done,file.size,sync.phase==='hash'?'is-soft':''),el('small','',`${stSize(file.done)} / ${stSize(file.size)}`));
        parts.push(box);
      }else if(sync.phase){parts.push(el('p','st-muted',drivePhases[sync.phase]||''));}
    }else{
      const last=sync?.result;
      parts.push(append(el('div','st-sync-top'),el('strong','','Đồng bộ'),el('span','st-pill is-ok','Đang chờ')));
      parts.push(el('p','st-sync-facts',last?`Lần chạy gần nhất ${new Date((sync.last||0)*1000).toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'})}: đưa lên ${last.uploaded} video (${stSize(last.bytes)})${last.failed?`, ${last.failed} video lỗi`:''}.`:'Tool tự kiểm tra mỗi phút và đưa video mới làm xong lên Drive.'));
    }
    if(sync?.recent?.length){
      const list=el('ul','st-recent');
      for(const item of sync.recent)list.append(append(el('li'),el('span','st-check','✓'),el('span','st-recent-name',item.job),el('small','',stSize(item.size))));
      parts.push(el('small','st-label','Vừa xong'),list);
    }
    for(const f of info?.failures||[])parts.push(el('p','studio-error',`Chưa đưa được ${f.title?'“'+f.title+'”':'một video'} lên Drive: ${f.message}`));
    const run=button(sync?.running?'Đang chạy…':'Đồng bộ ngay',async()=>{run.disabled=true;try{await request('/api/drive/sync',{method:'POST',body:'{}'});pollDrive(panel,info,true);}catch(error){toast(error.message);run.disabled=false;}},'secondary');
    run.disabled=!!sync?.running;
    parts.push(append(el('div','st-actions'),run,el('span','st-muted',`Đã lưu ${info.uploaded_videos} video · ${String(info.uploaded_gb).replace('.',',')} GB trên Drive`)));
    panel.replaceChildren(...parts);
  }
  function pollDrive(panel,info,soon){
    clearTimeout(panel._timer);const token=panel._token=(panel._token||0)+1;
    const tick=async()=>{
      if(!panel.isConnected||token!==panel._token)return;
      let sync;try{sync=await request('/api/drive/progress');}catch{panel._timer=setTimeout(tick,10000);return;}
      if(token!==panel._token)return;
      if(panel._wasRunning&&!sync.running){panel._wasRunning=false;const card=panel.closest('.studio-drive');if(card){renderDrive(card);return;}}
      panel._wasRunning=sync.running;
      renderDriveSync(panel,sync,info);
      panel._timer=setTimeout(tick,sync.running?1200:document.hidden?30000:8000);
    };
    panel._timer=setTimeout(tick,soon?400:0);
  }
  async function renderDrive(card) {
    // Settings → Google Drive: several accounts; finished videos move there (first account with room, then the next).
    if(!card.childElementCount)card.replaceChildren(stHead('Google Drive'),el('p','st-muted','Đang đọc…'));
    let info;try{info=await request('/api/drive/status');}catch(error){card.replaceChildren(stHead('Google Drive','Lỗi','bad'),el('p','studio-error',error.message));return;}
    const help=append(el('details','st-help'),el('summary','','Cách hoạt động'),
      el('p','','Video xong được đưa lên Drive vào thư mục Video/vu-an/<vụ án>, Video/truyen-doc/<tên truyện>… Tool so mã kiểm tra (MD5) với bản trên máy rồi mới xoá bản trên máy. Tool không bao giờ xoá gì trên Drive.'),
      el('p','','Tài khoản đứng đầu danh sách được dùng trước; sắp đầy thì tự sang tài khoản kế tiếp.'),
      el('p','','Địa chỉ chuyển hướng cần có trong OAuth client (Web application): '+location.origin+'/api/drive/oauth/callback'));
    if(!info.has_client){
      const file=el('input');file.type='file';file.accept='.json,application/json';file.hidden=true;
      file.onchange=async()=>{try{const raw=JSON.parse(await file.files[0].text());await request('/api/drive/client',{method:'PUT',body:JSON.stringify(raw)});toast('Đã lưu OAuth client.');renderDrive(card);}catch(error){toast(error.message);}finally{file.value='';}};
      card.replaceChildren(stHead('Google Drive','Chưa thiết lập','warn'),el('p','st-muted','Tải tệp OAuth client JSON tạo trong Google Cloud Console (đã bật Google Drive API).'),file,button('Chọn tệp OAuth client JSON',()=>file.click(),''),help);return;
    }
    const n=info.accounts.length;
    const list=el('div','st-accounts');
    for(const [i,a] of info.accounts.entries()){
      const row=el('div','st-account');
      const used=a.total_gb?a.total_gb-a.free_gb:0;
      const up=button('↑',async()=>{const ids=info.accounts.map(x=>x.id);ids.splice(i-1,0,ids.splice(i,1)[0]);await request('/api/drive/accounts/order',{method:'POST',body:JSON.stringify({ids})});renderDrive(card);},'st-icon');up.disabled=i===0;up.title='Dùng trước';up.setAttribute('aria-label','Đưa '+a.email+' lên đầu');
      const remove=button('Gỡ',async()=>{if(!confirm('Gỡ '+a.email+' khỏi tool? Tệp trên Drive vẫn giữ nguyên.'))return;await request('/api/drive/accounts/'+encodeURIComponent(a.id),{method:'DELETE'});renderDrive(card);},'st-link');
      append(row,append(el('div','st-account-top'),el('span','st-avatar',String(a.email||'?')[0].toUpperCase()),append(el('div','st-account-name'),el('strong','',a.email),el('small','',i===0?'Dùng trước':'Dự phòng '+i)),n>1?up:null,remove));
      if(a.ok&&a.total_gb){row.append(stBar(used,a.total_gb,used/a.total_gb>.9?'is-warn':''),el('small','st-muted',`Còn trống ${String(a.free_gb).replace('.',',')} GB / ${String(a.total_gb).replace('.',',')} GB`));}
      else row.append(el('small',a.ok?'st-muted':'studio-error',a.ok?'Dung lượng không giới hạn':'Lỗi: '+(a.error||'')));
      list.append(row);
    }
    if(!n)list.append(el('p','st-muted','Chưa có tài khoản nào. Thêm một tài khoản Google để bắt đầu.'));
    const add=button('+ Thêm tài khoản',async()=>{try{const r=await request('/api/drive/accounts/start',{method:'POST',body:'{}'});window.open(r.url,'_blank','noopener');toast('Đăng nhập Google trong tab mới, xong quay lại đây.');}catch(error){toast(error.message);}},'secondary');
    const set=(key)=>async(value,input)=>{try{await request('/api/drive/settings',{method:'PATCH',body:JSON.stringify({[key]:value})});}catch(error){input.checked=!value;toast(error.message);}};
    const switches=append(el('div','st-switches'),
      stSwitch(info.auto_upload,'Tự đưa video xong lên Drive','Video làm xong được đưa lên trong vòng một phút.',set('auto_upload')),
      stSwitch(info.delete_local,'Xoá bản trên máy sau khi lên Drive','Chỉ xoá khi tệp trên Drive khớp mã kiểm tra.',set('delete_local')),
      stSwitch(info.include_old,'Đưa cả video làm trước khi kết nối','Bật để dọn ổ đĩa: tool đưa dần cả video cũ lên.',set('include_old')),
      stSwitch(info.delete_after_post,'Xoá trên Drive sau khi đăng xong','Khi mọi bài đăng của video đã công khai, tool chuyển bản trên Drive vào Thùng rác (khôi phục được trong 30 ngày).',set('delete_after_post')));
    const panel=el('div','st-sync');
    const columns=append(el('div','st-drive-cols'),append(el('div','st-drive-left'),el('small','st-label','Tài khoản'),list,add,el('small','st-label','Tự động'),switches),panel);
    card.replaceChildren(stHead('Google Drive',n?`${n} tài khoản`:'Chưa có tài khoản',n?'ok':'warn'),columns,help);
    renderDriveSync(panel,info.sync,info);pollDrive(panel,info);
  }
  async function renderOutputRoot(card) {
    // Settings → Nơi lưu video: new videos go to <folder>\<project>\…; earlier videos stay where they are.
    card.replaceChildren(stHead('Nơi lưu video'),el('p','notice','Đang đọc…'));
    let info;try{info=await request('/api/settings/output-root');}catch(error){card.replaceChildren(el('h3','','Nơi lưu video'),el('p','studio-error',error.message));return;}
    const input=el('input');input.type='text';input.value=info.root;input.setAttribute('aria-label','Thư mục lưu video');input.placeholder='Ví dụ D:\\Videos';
    const drives=el('div','studio-drive-list');
    for(const drive of info.drives||[]){const chip=button(`${drive.drive} · ${drive.free_gb} GB trống`,()=>{input.value=drive.drive+'\\Videos';input.focus();},'secondary');chip.title=`Dùng ${drive.drive}\\Videos`;drives.append(chip);}
    const save=button('Lưu nơi lưu',async()=>{save.disabled=true;try{const next=await request('/api/settings/output-root',{method:'PUT',body:JSON.stringify({path:input.value})});toast('Video mới sẽ lưu vào '+next.root+'.');renderOutputRoot(card);}catch(error){toast(error.message);}finally{save.disabled=false;}},'');
    const free=info.free_gb==null?'':` · còn trống ${info.free_gb} GB / ${info.total_gb} GB`;
    card.querySelector('.st-head').append(el('span','st-pill is-ok',info.free_gb==null?'Đã chọn':`còn ${info.free_gb} GB`));
    append(card,el('p','notice',`Đang lưu vào ${info.root}${free}.`),
      el('p','notice','Video mới lưu theo cấu trúc <thư mục>\\<tên dự án hoặc tên truyện>\\…, giống hiện tại. Video đã làm trước đó giữ nguyên chỗ cũ, vẫn xem, tải và xoá được trong Kho video.'),
      drives,append(el('div','studio-output-row'),input,save));
    card.querySelector('.notice').remove();
    if(info.previous?.length)card.append(el('p','notice','Thư mục cũ vẫn được theo dõi: '+info.previous.join(', ')));
  }
  async function openLogs() {
    // Latest job events (newest first) and the ComfyUI GPU log, read-only.
    const modal=dialog('Nhật ký');const out=el('pre','st-log','Đang đọc…');const reload=button('Làm mới',()=>load(),'secondary');
    append(modal.box,out,append(el('div','st-actions'),reload));
    const load=async()=>{try{const d=await request('/api/system/logs');const lines=(d.events||[]).map(ev=>`[${new Date(ev.at*1000).toLocaleTimeString('vi-VN')}] ${String(ev.job||'').slice(0,8)} · ${ev.stage||'INIT'} · ${ev.event}: ${ev.detail??''}`);
      out.textContent=(lines.length?lines.join('\n'):'Chưa có sự kiện nào.')+(d.comfy_log?'\n\n— ComfyUI —\n'+d.comfy_log:'');}catch(error){out.textContent='Không đọc được nhật ký: '+error.message;}};
    load();
  }
  function installSettings() {const root=$('#studio-settings');root.classList.add('st-page');root.append(pageHeader('Cài đặt','Lưu trữ, đăng bài, thông báo và kết nối tạo video.'));
    const group=(title,...cards)=>{const box=el('section','st-group');box.append(el('h2','st-group-title',title),append(el('div','st-grid'),...cards));root.append(box);return box;};
    const connection=$('#studioConnection');connection.classList.add('studio-connection','st-card');connection.hidden=false;connection.querySelector('h2').textContent='Kết nối tạo video';
    // The long list of runtime checks folds into one line: "14/14 đạt"; it opens by itself when something fails.
    const checks=$('#checks'),connector=$('#connectorStatus');
    if(checks&&!checks.closest('.st-checks')){
      const fold=el('details','st-checks st-help');const summary=el('summary','','Kiểm tra hệ thống');fold.append(summary);checks.before(fold);fold.append(checks);if(connector)fold.append(connector);
      const count=()=>{const pass=checks.querySelectorAll('.check.pass').length,bad=checks.querySelectorAll('.check.error').length;
        summary.textContent=pass+bad?(bad?`Kiểm tra hệ thống: ${bad} mục cần xử lý`:`Kiểm tra hệ thống: ${pass}/${pass} mục đạt`):'Kiểm tra hệ thống';fold.classList.toggle('is-bad',bad>0);if(bad)fold.open=true;};
      new MutationObserver(count).observe(checks,{childList:true,subtree:true});count();
      for(const note of connection.querySelectorAll(':scope>p.notice'))if(note!==connector)note.hidden=true;
    }
    const channels=el('section','card st-card st-wide');channels.id='studioSettingsChannels';channels.append(el('h3','','Tài khoản đăng video'));
    const storage=el('section','card st-card studio-output-root');storage.id='studioSettingsOutput';renderOutputRoot(storage);
    const driveCard=el('section','card st-card studio-drive st-wide');driveCard.id='studioSettingsDrive';renderDrive(driveCard);
    const notifyCard=el('section','card st-card studio-notify');notifyCard.id='studioSettingsNotify';renderNotify(notifyCard);
    const tools=el('section','card st-card');tools.id='studioSettingsTools';const resourceLink=el('a','','Mở kho tài nguyên →');resourceLink.href='/resources';
    append(tools,stHead('Công cụ & trợ giúp'),el('p','notice','Khi gặp lỗi, xem nhật ký hoặc kiểm tra hệ thống trong thẻ Kết nối tạo video.'),append(el('div','st-actions'),resourceLink),append(el('div','st-actions'),button('Xem nhật ký',openLogs,'secondary')));
    group('Lưu trữ video',driveCard,storage);
    group('Đăng bài và thông báo',channels,notifyCard);
    const services=el('section','card st-card st-wide studio-services');services.id='studioSettingsServices';renderServices(services);
    group('Tạo video',connection,tools,services);
  }

  // ---- Dịch vụ nền: ComfyUI (images, music) and the dedicated Chrome (ChatGPT, Flow): status and stop / start / restart.
  async function renderServices(card) {
    clearTimeout(state.servicesTimer);
    let data;
    try {data=await request('/api/system/services');}
    catch(error){card.replaceChildren(stHead('Dịch vụ nền'),el('p','studio-error',error.message));return;}
    const labels={restart:'Khởi động lại',stop:'Tắt',start:'Bật'};
    const row=(service,title,help,info)=>{
      const task=info.task||{};
      const line=append(el('div','studio-service'),append(el('div','studio-service-info'),el('strong','',title),
        el('span','studio-service-state'+(info.running?' is-on':info.running===false?' is-off':''),task.busy?('Đang '+labels[task.busy].toLowerCase()+'…'):info.label||''),
        el('span','st-muted',help),task.message&&!task.busy?el('span','st-muted',task.message):null));
      const actions=el('div','st-actions');
      for(const action of ['restart','stop','start']){
        const go=button(labels[action],async()=>{
          const ask=action==='start'?null:(service==='comfy'?'ComfyUI':'Chrome riêng')+': '+labels[action].toLowerCase()+'?';
          if(ask&&!global.confirm(ask))return;
          try{await request('/api/system/services/'+service+'/'+action,{method:'POST',body:JSON.stringify({})});}
          catch(error){
            if(/Đang có video/.test(error.message)&&global.confirm(error.message+'\n\nVẫn '+labels[action].toLowerCase()+'?')){
              try{await request('/api/system/services/'+service+'/'+action,{method:'POST',body:JSON.stringify({force:true})});}catch(again){toast(again.message);}
            } else toast(error.message);
          }
          renderServices(card);
        },action==='restart'?'':'secondary');
        go.disabled=Boolean(task.busy)||(action==='start'&&info.running)||(action==='stop'&&info.running===false);
        actions.append(go);
      }
      line.append(actions);return line;
    };
    card.replaceChildren(stHead('Dịch vụ nền'),
      row('comfy','ComfyUI','Vẽ ảnh ComfyUI và tạo nhạc nền. Khởi động lại khi bị treo hoặc báo thiếu VRAM vô lý.',data.comfy),
      row('chrome','Chrome riêng','ChatGPT, Flow, Meta và đọc bài Facebook. Khởi động lại giữ nguyên đăng nhập.',data.chrome));
    if((data.comfy.task||{}).busy||(data.chrome.task||{}).busy||state.page==='settings')
      state.servicesTimer=setTimeout(()=>{if(card.isConnected&&state.page==='settings')renderServices(card);},(data.comfy.task||{}).busy||(data.chrome.task||{}).busy?3000:15000);
  }

  function clock(seconds) {const s=Math.max(0,Math.round(Number(seconds)||0));const h=Math.floor(s/3600),m=Math.floor(s%3600/60),r=String(s%60).padStart(2,'0');return h?h+':'+String(m).padStart(2,'0')+':'+r:String(m).padStart(2,'0')+':'+r;}
  function queueMatches(item) {const f=state.queueFilter;if(f.style&&item.style!==f.style)return false;const q=f.q.trim().toLocaleLowerCase('vi');if(!q)return true;return [item.title,item.content,item.project].some(v=>String(v||'').toLocaleLowerCase('vi').includes(q));}
  function queueControls(root) {
    const controls=el('div','studio-queue-controls');controls.dataset.queueControls='true';const chips=el('div','studio-chips');chips.setAttribute('role','group');chips.setAttribute('aria-label','Lọc theo phong cách');
    for(const [value,label] of [['','Tất cả'],...Object.entries(filterStyleLabels)]){const chip=button(label,()=>{state.queueFilter.style=value;for(const node of chips.children)node.setAttribute('aria-pressed',String(node===chip));renderQueueList(root);});chip.className='studio-chip';chip.setAttribute('aria-pressed',String(state.queueFilter.style===value));chips.append(chip);}
    const search=el('input','studio-queue-search');search.type='search';search.placeholder='Tìm video, kịch bản...';search.setAttribute('aria-label','Tìm video trong hàng đợi');search.value=state.queueFilter.q;search.oninput=()=>{state.queueFilter.q=search.value;renderQueueList(root);};
    return append(controls,chips,search);
  }
  const providerLabels = {chatgpt:'ChatGPT',gemini:'Gemini'};
  function confirmAction(title,text,label,action) {const modal=dialog(title);const go=button(label,async()=>{go.disabled=true;try{await action();modal.close();}catch(error){go.disabled=false;toast(error.message);}},'');append(modal.box,el('p','notice',text),append(el('div','studio-dialog-actions'),button('Thôi',modal.close),go));}
  function queueThumb(item) {const thumb=el('div','studio-queue-thumb');const src=item.thumbnail&&localURL(item.thumbnail);if(src){const img=el('img');img.src=src;img.alt='';img.loading='lazy';thumb.append(img);}else thumb.append(el('span','','▷'));return thumb;}
  function queueMeta(item) {const req=item.job?.request||item.request||item.defaults||{};return [filterStyleLabels[item.style],req.voice_id,req.speech_engine==='khanhtts'?'KhanhTTS':'VieNeu'].filter(Boolean).join(' · ');}
  function queueRow(item,kind,number,waiting) {
    const STAGE_LABELS = labelsFor(item), KEPT_LABELS = keptFor(item), stageLabel = stage => STAGE_LABELS[stage]||'Đang xử lý';
    const row=el('article','studio-queue-row studio-queue-'+kind);
    const body=append(el('div','studio-queue-body'),el('h3','',item.title||item.content?.slice(0,70)||'Video'));
    const actions=el('div','studio-queue-actions');const open=()=>global.openProject(item.project||'Dự án mặc định',item.job_id);
    if(kind==='active'){
      const stages=Object.keys(STAGE_LABELS),step=stages.indexOf(item.job?.stage);
      body.append(el('p','',[queueMeta(item),item.job?.stage?'Bước '+(step+1)+'/'+stages.length+' · '+stageLabel(item.job.stage):'Đang chuẩn bị'].filter(Boolean).join(' · ')));
      const progress=el('progress','studio-progress');progress.max=100;const value=Number(item.job?.progress||0);progress.value=value<=1?value*100:value;progress.setAttribute('aria-label','Tiến độ video');body.append(progress);
      const current=item.job?.latest_event?.message||item.job?.latest_event?.detail;if(current)body.append(el('p','studio-queue-current',current));
      const kept=Object.keys(KEPT_LABELS).filter(key=>key in (item.job?.checkpoints||{}));if(kept.length)body.append(el('p','studio-queue-kept','Đã lưu: '+kept.map(key=>KEPT_LABELS[key]).join(', ')));
      if(item.job_id)actions.append(button('Chi tiết',open));
      if(item.job?.cancel){body.append(el('p','notice','Đang hủy… video sẽ dừng sau vài giây.'));const wait=button('Đang hủy…',()=>{});wait.disabled=true;actions.append(wait);}
      else actions.append(button('Dừng video',()=>confirmAction('Dừng video đang chạy?','Các bước đã xong được giữ lại; bạn có thể tiếp tục sau trong mục Đã xong.','Dừng video',()=>queueAction(item,'cancel'))));
    } else if(kind==='waiting'){
      body.append(el('p','',[queueMeta(item),item.state==='waiting'?'Chờ điều kiện chạy':''].filter(Boolean).join(' · ')));
      const pos=waiting.indexOf(item);for(const [delta,label,hint] of [[-1,'↑','Chạy sớm hơn'],[1,'↓','Chạy muộn hơn']]){const b=button(label,()=>reorderQueue(item.id,delta));b.disabled=Boolean(item.job_id)||pos+delta<0||pos+delta>=waiting.length;b.title=item.job_id?'Video đã được nhận; chỉ đổi thứ tự mục chưa bắt đầu':hint;b.setAttribute('aria-label',hint);actions.append(b);}
      if(item.job_id)actions.append(button('Chi tiết',open),button('Dừng video',()=>queueAction(item,'cancel')));else actions.append(button('Bỏ qua',()=>queueAction(item,'skip')));
    } else if(kind==='attention'){
      const why=explainQueueError(item);body.append(el('p','',queueMeta(item)),el('p','studio-error',why.text));
      if(item.retry_requested)body.append(el('p','notice','Sẽ thử lại ngay sau video đang chạy.'));else if(why.kept){const kept=Object.keys(KEPT_LABELS).filter(key=>key in (item.job?.checkpoints||{})).map(key=>KEPT_LABELS[key]);const note=['chatgpt','comfy'].includes(why.action)&&item.job_id?(kept.length?'Đã giữ: '+kept.join(', ')+'. ':'')+'Tiếp tục sẽ dùng các bước hợp lệ đã có. Tạo lượt mới là một tác vụ riêng.':why.kept;body.append(el('p','notice',note));}
      if(why.detail){const more=el('details','studio-queue-detail');state.queueDetailOpen??=new Set();more.open=state.queueDetailOpen.has(item.id);more.ontoggle=()=>{if(more.open)state.queueDetailOpen.add(item.id);else state.queueDetailOpen.delete(item.id);};append(more,el('summary','','Chi tiết'),el('code','',why.detail));body.append(more);}
      if(!item.retry_requested){
        if(item.job_id)actions.append(button('Tiếp tục từ bước '+(STAGE_LABELS[item.job?.stage]||'bị gián đoạn').toLocaleLowerCase('vi'),()=>queueAction(item,'retry'),''));
        else actions.append(button('Thử lại',()=>queueAction(item,'retry'),''));
        if(why.action==='chatgpt')actions.append(button('Tạo lượt mới bằng ChatGPT',()=>rerunItem(item,{text_provider:'chatgpt'})));
        else if(why.action==='comfy')actions.append(button('Tạo lượt mới bằng ComfyUI',()=>rerunItem(item,{image_provider:'comfy',flow_batch_size:1})));
      }
      if(item.job_id)actions.append(button('Chi tiết',open));
      if(item.job_id&&!item.retry_requested)actions.append(button('Xóa',()=>confirmAction('Xóa video lỗi?','Video này và các file tạm của nó sẽ bị xóa khỏi máy. Không hoàn tác được.','Xóa',()=>deleteQueueJob(item))));
    } else {
      body.append(el('p','',[queueMeta(item),item.superseded?'Đã chạy lại':labels[item.state]||item.state].filter(Boolean).join(' · ')));
      if(item.job_id&&item.state==='completed')actions.append(button('Chi tiết',open));
      else if(!item.superseded&&['skipped','cancelled'].includes(item.state))actions.append(button(item.state==='cancelled'&&item.job_id?'Tiếp tục':'Đưa lại vào hàng',()=>queueAction(item,'retry')));
    }
    const duration=el('div','studio-queue-duration',item.duration_seconds?clock(item.duration_seconds):'—');duration.title='Độ dài';
    return append(row,el('div','studio-queue-number',number?String(number):''),queueThumb(item),body,duration,actions);
  }
  function queueSection(title,count,rows,cls) {const section=el('section','studio-queue-section '+(cls||''));append(section,el('h3','studio-queue-section-title',title+(count!=null?' · '+count:'')),...rows);return section;}
  function renderQueueList(root,force=true) {
    const all=state.queue?.items||[];
    // Skip identical refreshes so open menus, hover and focus survive the 5-second poll.
    const signature=JSON.stringify([state.queue?.paused,state.queueFilter,all.map(i=>[i.id,i.state,i.updated,i.retry_requested,i.message,i.thumbnail,i.duration_seconds,i.job?.stage,i.job?.progress,i.job?.cancel])]);
    if(!force&&signature===state.queueSignature&&root.querySelector('.studio-queue-list'))return;state.queueSignature=signature;const groups=queueGroups(all.filter(queueMatches));
    const list=el('div','studio-queue-list');list.setAttribute('aria-label','Danh sách video trong hàng đợi');
    if(!all.length)list.append(empty('Hàng đợi đang trống','Dùng Tạo video để thêm một hoặc nhiều kịch bản.',button('Tạo video',()=>navigate('batch'))));
    else{
      list.append(queueSection('Đang chạy',null,groups.active.length?groups.active.map(i=>queueRow(i,'active')):[el('p','notice',state.queue.paused?'Hàng đợi đang tạm dừng.':groups.waiting.length?'Video kế tiếp sẽ bắt đầu trong giây lát.':'Không có video nào đang chạy.')],'running'));
      if(groups.attention.length)list.append(queueSection('Cần xử lý',groups.attention.length,groups.attention.map(i=>queueRow(i,'attention')),'attention'));
      if(groups.waiting.length)list.append(queueSection('Chờ chạy',groups.waiting.length,groups.waiting.map((i,n)=>queueRow(i,'waiting',n+1,groups.waiting)),'waiting'));
      if(groups.done.length){const done=el('details','studio-queue-section studio-queue-done');done.open=!!state.queueDoneOpen;done.append(el('summary','studio-queue-section-title','Đã xong · '+groups.done.length));const fill=()=>{if(done.children.length===1)done.append(...groups.done.slice(0,60).map(i=>queueRow(i,'done')));};if(done.open)fill();done.ontoggle=()=>{state.queueDoneOpen=done.open;if(done.open)fill();};list.append(done);}
    }
    const old=root.querySelector('.studio-queue-list');if(old)old.replaceWith(list);else root.append(list);
  }
  async function loadQueue() {const root=$('#studio-queue');try {const data=await request('/api/factory/queue');state.queue=data;state.queueFilter??={style:'',q:''};updateQueueBadge(data);
      const header=pageHeader('Hàng đợi',data.paused?'Đang tạm dừng. Video đang chạy vẫn làm cho xong.':'Chạy lần lượt. Bước đã hoàn tất được giữ lại.',button(data.paused?'Tiếp tục hàng đợi':'Tạm dừng sau video này',async()=>{try{await request('/api/factory/queue/pause',{method:'POST',body:JSON.stringify({paused:!data.paused})});await loadQueue();}catch(error){toast(error.message);}}));
      // Keep the controls (and a half-typed search) across the 5-second refresh; rebuild only the data parts.
      const controls=root.querySelector(':scope>[data-queue-controls]'),oldHeader=root.querySelector(':scope>.studio-page-header');
      const fresh=!(controls&&oldHeader);if(!fresh){if(oldHeader.dataset.paused!==String(data.paused))oldHeader.replaceWith(header);}else root.replaceChildren(header,controls||queueControls(root));header.dataset.paused=String(data.paused);
      let layout=root.querySelector('.studio-queue-layout');if(!layout){layout=append(el('div','studio-queue-layout'),el('section','studio-queue-main'),el('aside','studio-queue-context'));const oldList=root.querySelector('.studio-queue-list');if(oldList)layout.firstElementChild.append(oldList);root.append(layout);}
      const groups=queueGroups(data.items||[]);let summary=root.querySelector('.studio-queue-summary');if(!summary){summary=el('div','studio-queue-summary');root.insertBefore(summary,root.querySelector(':scope>[data-queue-controls]')||layout);}summary.replaceChildren(...[['Đang chạy',groups.active.length],['Chờ chạy',groups.waiting.length],['Cần xử lý',groups.attention.length],['Hoàn tất',groups.done.length]].map(([label,count])=>append(el('div'),el('strong','',count),el('span','',label))));
      renderQueueList(layout.firstElementChild,fresh);renderQueueContext(layout.lastElementChild,groups,data.paused);
    }catch(error){errorNode(root,error);}}
  function renderQueueContext(root,groups,paused) {const item=groups.active[0]||groups.attention[0],job=item?.job||{},cp=job.checkpoints||{};root.replaceChildren(el('h3','',item?'Tiến độ video đang chạy':'Hàng đợi'));if(item){root.firstElementChild.textContent=groups.active.length?'Tiến độ video đang chạy':'Video cần xử lý';root.append(el('p','notice',item.title||'Video'));const stages=el('ol','studio-job-steps');for(const [key,label] of Object.entries(STAGE_LABELS)){const node=el('li',key in cp?'done':job.stage===key?'current':'',label);if(key in cp)node.prepend(el('span','','✓ '));stages.append(node);}root.append(stages);}else root.append(el('p','notice','Chưa có video đang chạy. Thêm kịch bản ở Tạo video để bắt đầu.'));root.append(el('p','studio-queue-help',paused?'Hàng đợi đã tạm dừng; video hiện tại vẫn chạy đến hết.':'Video chạy lần lượt để giữ ổn định tài nguyên.'),el('h3','','Kết nối'),button('Mở bảng hệ thống',()=>navigate('settings')),button('Mở Kho video →',()=>navigate('library')));}
  function updateQueueBadge(data) {const node=document.querySelector('[data-studio-nav="queue"]');if(!node)return;const count=queueGroups(data.items||[]).attention.length;let badge=node.querySelector('.studio-nav-badge');if(!count){badge?.remove();node.removeAttribute('aria-label');return;}if(!badge){badge=el('span','studio-nav-badge');node.append(badge);}badge.textContent=String(count);badge.title=count+' video cần xử lý';node.setAttribute('aria-label','Hàng đợi, '+count+' video cần xử lý');}
  async function refreshQueueBadge() {if(state.page==='queue')return;try{updateQueueBadge(await request('/api/factory/queue'));}catch{}}
  function stageLabel(stage) {return STAGE_LABELS[stage]||'Đang xử lý';}
  async function queueAction(item,action) {try{const scope=action==='retry'?await factoryScope():resolveScope(location.pathname);const result=await request('/api/factory/items/'+encodeURIComponent(item.id)+'/'+action,{method:'POST',headers:scope?{'X-Connector-Scope':scope}:{},body:'{}'});if(action==='retry'&&result.retry_requested)toast('Sẽ thử lại ngay sau video đang chạy.');await loadQueue();}catch(error){toast(error.message);}}
  async function rerunItem(item,overrides) {try{const scope=await factoryScope();await request('/api/factory/batches',{method:'POST',headers:{'Idempotency-Key':'rerun-'+item.id+'-'+Object.entries(overrides).map(([k,v])=>k+'='+v).join('&'),...(scope?{'X-Connector-Scope':scope}:{})},body:JSON.stringify(rerunPayload(item,overrides))});toast('Đã xếp lại vào hàng đợi.');await loadQueue();}catch(error){toast(error.message);}}
  async function deleteQueueJob(item) {await request('/api/jobs/'+encodeURIComponent(item.job_id)+'/delete',{method:'POST',body:JSON.stringify({delete_files:true,confirm:true})});toast('Đã xóa video lỗi.');await loadQueue();}
  async function reorderQueue(id,delta) {const ids=queueGroups(state.queue?.items||[]).waiting.filter(i=>!i.job_id&&i.state!=='dispatching').map(i=>i.id);const index=ids.indexOf(id);if(index<0||index+delta<0||index+delta>=ids.length)return;[ids[index],ids[index+delta]]=[ids[index+delta],ids[index]];try{await request('/api/factory/queue/reorder',{method:'POST',body:JSON.stringify({item_ids:ids})});await loadQueue();}catch(error){toast(error.message);}}

  function filterControl(label,name,options) {const wrapper=el('label');wrapper.append(el('span','',label));const node=name==='q'||name==='project'?el('input'):el('select');node.name=name;if(node.tagName==='INPUT'){node.type=name==='q'?'search':'text';node.placeholder=name==='q'?'Tìm video…':'Tên dự án';node.value=state.library[name];}else for(const [value,title] of options){const option=el('option','',title);option.value=value;option.selected=state.library[name]===value;node.append(option);}node.onchange=()=>{state.library[name]=node.value;state.library.page=1;loadLibrary();};if(node.tagName==='INPUT')node.oninput=()=>{clearTimeout(node.searchTimer);node.searchTimer=setTimeout(()=>node.onchange(),350);};wrapper.append(node);return wrapper;}
  function libraryHeader(root) {
    root.replaceChildren(pageHeader('Kho video','Xem video và lưu dấu bài đã đăng.'));
    const tabs=el('div','studio-calendar-toolbar');tabs.setAttribute('aria-label','Nội dung Kho video');
    for(const [value,label] of [['videos','Video'],['history','Sổ đăng'],['facebook','Số liệu kênh']]){const tab=button(label,()=>{state.libraryView=value;return loadLibrary();});tab.setAttribute('aria-pressed',String(state.libraryView===value));tabs.append(tab);}root.append(tabs);
  }
  async function loadFacebookReels(refresh=false) {
    // Số liệu kênh: Facebook Page Reels (views, comments, likes, copyright, caption check, reach with read_insights)
    // and YouTube uploads (views, likes, comments, visibility), one connected channel at a time.
    const root=$('#studio-library'),ticket=++state.request;
    if(!root.querySelector('.st-reels'))libraryHeader(root);
    let box=root.querySelector('.st-reels');if(!box){box=el('section','st-reels');root.append(box);}
    if(!state.channels?.length||!state.channelsAt||Date.now()-state.channelsAt>60000){try{const data=await request('/api/publishing/channels');state.channels=data.items||[];state.channelsAt=Date.now();}catch{}}
    const channels=state.channels.filter(c=>c.connected===true&&String(c.id).includes(':'));
    if(!channels.length){box.replaceChildren(el('p','st-muted','Chưa kết nối kênh nào.'),button('Mở cài đặt',()=>navigate('settings'),'secondary'));return;}
    if(!channels.some(c=>c.id===state.statsChannel))state.statsChannel=(channels.find(c=>c.platform==='facebook')||channels[0]).id;
    const current=channels.find(c=>c.id===state.statsChannel);
    const chips=el('div','st-stats-chips');
    for(const channel of channels){const chip=button((channel.platform==='facebook'?'Facebook · ':'YouTube · ')+(channel.name||channel.id).split(' · ')[0],()=>{state.statsChannel=channel.id;box.replaceChildren();loadFacebookReels();},'studio-chip');chip.setAttribute('aria-pressed',String(channel.id===state.statsChannel));chips.append(chip);}
    if(!box.querySelector('.st-stats-chips'))box.replaceChildren(chips,el('div','studio-loading','Đang đọc số liệu…'));
    const facebook=current.platform==='facebook';
    let data;try{data=await request((facebook?'/api/publishing/facebook/reels':'/api/publishing/youtube/videos')+'?channel_id='+encodeURIComponent(current.id)+(refresh?'&refresh=true':''));}
    catch(error){if(ticket!==state.request)return;box.replaceChildren(chips,el('p','studio-error',error.message),button('Mở cài đặt',()=>navigate('settings'),'secondary'));return;}
    if(ticket!==state.request)return;
    const num=v=>typeof v==='number'?v.toLocaleString('vi-VN'):'—';
    const when=new Date(data.checked_at*1000).toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'});
    const reload=button('Làm mới',()=>loadFacebookReels(true),'secondary');
    const dashboard=el('a','button secondary',facebook?'Xem kiếm tiền (Professional Dashboard)':'Mở YouTube Studio');
    dashboard.href=facebook?'https://www.facebook.com/professional_dashboard':'https://studio.youtube.com/channel/'+current.id.split(':')[1];dashboard.target='_blank';dashboard.rel='noopener';
    const summary=facebook?` · ${num(data.page.followers)} người theo dõi · ${data.items.length} Reels gần nhất`:` · ${num(data.page.followers)} người đăng ký · ${num(data.page.views)} lượt xem · ${num(data.page.videos)} video`;
    const head=append(el('div','st-reels-head'),append(el('div'),el('strong','',data.page.name),el('span','st-muted',summary+` · đọc lúc ${when}`)),append(el('div','st-actions'),reload,dashboard));
    const notes=facebook?[el('p','st-muted','Facebook không cho tool đọc trạng thái kiếm tiền: Reels nào bị gắn "nên xem" thì mở Professional Dashboard để kiểm tra.')]:[];
    if(facebook&&!data.insights)notes.push(el('p','st-muted','Chưa có quyền read_insights nên chưa thấy lượt tiếp cận và thời gian xem.'));
    const list=el('div','st-reels-list'+(facebook?'':' is-wide'));
    const verdictText={fix:'Lời đăng nên sửa',review:'Lời đăng nên xem lại',safe:'Lời đăng ổn'};
    const privacyText={public:'Công khai',unlisted:'Không công khai',private:'Riêng tư'};
    let flags={};try{flags=(await request('/api/shorts/flags')).items||{};}catch{}
    for(const item of data.items){
      const card=el('article','st-reel'+(item.low?' is-low':''));
      const thumb=el('a','st-reel-thumb');thumb.href=item.url||'#';thumb.target='_blank';thumb.rel='noopener';
      if(item.picture){const img=el('img');img.src=item.picture;img.alt='';img.loading='lazy';img.referrerPolicy='no-referrer';thumb.append(img);}
      if(item.length)thumb.append(el('span','studio-video-length',clock(item.length)));
      const first=facebook?(String(item.caption||'').split('\n').find(Boolean)||'(không có lời đăng)'):item.title;
      const stats=el('div','st-reel-stats');
      const stat=(label,value)=>stats.append(append(el('span'),el('strong','',value),el('small','',label)));
      stat('lượt xem',num(item.views));if(facebook)stat('người xem',num(item.post_views));stat('bình luận',num(item.comments));stat('thích',num(item.likes));
      if(item.insights?.reach!=null)stat('tiếp cận',num(item.insights.reach));
      if(item.insights?.avg_watch_ms!=null)stat('xem TB',clock(item.insights.avg_watch_ms/1000));
      if(item.insights?.new_followers!=null)stat('theo dõi mới',num(item.insights.new_followers));
      const tags=el('div','st-reel-tags');
      if(item.low)tags.append(el('span','st-pill is-warn',facebook?'Lượt xem thấp hẳn so với Trang: nên xem trạng thái':'Lượt xem thấp hẳn so với kênh'));
      const hot=flags[String(item.id)];
      if(hot){card.classList.add('is-hot');tags.append(el('span','st-pill is-ok','Bản ngắn đang hút ('+num(hot.views)+' lượt, gấp '+(hot.views/hot.median).toFixed(1)+' lần): nên tự đăng Reel bản đầy đủ'));}
      if(facebook){
        tags.append(el('span','st-pill '+(item.check.verdict==='fix'?'is-bad':item.check.verdict==='review'?'is-warn':'is-ok'),verdictText[item.check.verdict]));
        tags.append(el('span','st-pill '+(item.copyright==='match'?'is-bad':item.copyright==='clear'?'is-ok':''),item.copyright==='match'?'Trùng bản quyền':item.copyright==='clear'?'Bản quyền ổn':'Đang kiểm tra bản quyền'));
        if(!item.published)tags.append(el('span','st-pill is-warn','Chưa công khai'));
      }else{
        tags.append(el('span','st-pill '+(item.privacy==='public'?'is-ok':'is-warn'),item.publish_at&&item.privacy==='private'?'Hẹn công khai '+new Date(item.publish_at).toLocaleString('vi-VN',{dateStyle:'short',timeStyle:'short'}):privacyText[item.privacy]||item.privacy||'—'));
      }
      if(item.tool)tags.append(el('span','st-pill','Đăng bằng tool'));
      const body=append(el('div','st-reel-body'),el('strong','st-reel-title',first),el('small','st-muted',item.created?new Date(item.created).toLocaleString('vi-VN',{dateStyle:'short',timeStyle:'short'}):''),stats,tags);
      const words=facebook?item.check.issues.filter(i=>i.level!=='note'):[];
      if(words.length){const more=el('details','st-help');more.append(el('summary','',`${words.length} chỗ trong lời đăng`));
        for(const issue of words)more.append(el('p','',`“${issue.text}” · ${issue.label}`+(issue.replace?.length?` · thử: ${issue.replace.slice(0,2).join(', ')}`:'')));body.append(more);}
      append(card,thumb,body);list.append(card);
    }
    if(!data.items.length)list.append(el('p','st-muted',facebook?'Trang chưa có Reels nào.':'Kênh chưa có video nào.'));
    box.replaceChildren(chips,head,...notes,list);
  }
  async function loadPublicationHistory() {
    const root=$('#studio-library'),ticket=++state.request;
    try{const data=await request('/api/publication-history?'+filterQuery(state.publication));if(ticket!==state.request)return;
      const focused=document.activeElement,focusName=root.contains(focused)?focused.name:null,selection=typeof focused?.selectionStart==='number'?focused.selectionStart:null;
      libraryHeader(root);root.append(el('p','notice','Các bài bạn xác nhận đã đăng vẫn được lưu ở đây sau khi xóa job và tệp. Giờ Việt Nam (UTC+7).'));
      const filters=el('div','studio-filters');
      for(const [name,label,options] of [['q','Tìm bài đã đăng',null],['platform','Nền tảng',[['','Mọi nền tảng'],...Object.entries(PUBLICATION_PLATFORMS)]],['page_size','Số bài mỗi trang',[['10','10'],['20','20'],['30','30']]]]){
        const wrapper=el('label'),control=el(name==='q'?'input':'select');control.name='history_'+name;
        if(name==='q'){control.type='search';control.placeholder='Tìm tên video hoặc kênh…';control.value=state.publication.q;}
        else for(const [value,title] of options){const option=el('option','',title);option.value=value;option.selected=String(state.publication[name])===value;control.append(option);}
        control.onchange=()=>{state.publication[name]=name==='page_size'?Number(control.value):control.value;state.publication.page=1;loadPublicationHistory();};
        if(name==='q')control.oninput=()=>{clearTimeout(control.searchTimer);control.searchTimer=setTimeout(()=>control.onchange(),350);};
        append(wrapper,el('span','',label),control);filters.append(wrapper);
      }
      root.append(filters);const list=el('div','studio-schedule-list');
      if(!data.items?.length)list.append(empty('Chưa có bài đã đăng','Sau khi đăng video, chọn Đã đăng & dọn để lưu thông tin và xóa job/tệp.'));
      for(const entry of data.items||[])list.append(publicationRow(entry));root.append(list);
      const pages=Math.max(1,data.total_pages||1);state.publication.page=data.page||state.publication.page;
      root.append(pager(state.publication.page,pages,(data.total||0)+' bài',page=>{state.publication.page=page;loadPublicationHistory();}));
      if(focusName){const replacement=root.querySelector('[name="'+focusName+'"]');replacement?.focus();if(selection!=null)replacement?.setSelectionRange?.(selection,selection);}
    }catch(error){if(ticket===state.request){libraryHeader(root);const message=el('p','studio-error',error.message);message.setAttribute('role','alert');root.append(message,button('Thử lại',()=>loadPublicationHistory()));}}
  }
  function publicationDate(value) {const date=new Date(value);return Number.isFinite(date.getTime())?date.toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'Chưa có ngày đăng';}
  function publicationDestinations(entry) {
    const seen=new Set(),result=[];
    for(const post of [entry,...(Array.isArray(entry.posts)?entry.posts:[])]){
      if(!post||typeof post!=='object')continue;
      const platform=String(post.platform||'other'),channel=String(post.channel_name||'').trim(),url=httpsPostURL(post.post_url),timestamp=Date.parse(post.published_at);
      const key=JSON.stringify([platform,channel,url,Number.isFinite(timestamp)?timestamp:String(post.published_at||'')]);if(seen.has(key))continue;seen.add(key);
      result.push({platform:PUBLICATION_PLATFORMS[platform]||'Khác',channel,url,published_at:post.published_at});
    }return result;
  }
  function publicationRow(entry) {
    const when=publicationDate(entry.published_at);
    const summary=publicationSummary(entry),body=append(el('div'),el('h3','',summary.title),el('p','',when+' · '+summary.platform+(summary.channel?' · '+summary.channel:'')),el('p',summary.pending?'notice':'',summary.cleanup));
    if(summary.url){const link=el('a','button secondary','Mở bài đã đăng');link.href=summary.url;link.target='_blank';link.rel='noopener noreferrer';body.append(link);}
    for(const post of publicationDestinations(entry).slice(1)){
      const destination=append(el('div','studio-video-meta'),el('p','',publicationDate(post.published_at)+' · '+post.platform+(post.channel?' · '+post.channel:'')));
      if(post.url){const link=el('a','button secondary','Mở bài trên '+post.platform);link.href=post.url;link.target='_blank';link.rel='noopener noreferrer';destination.append(link);}body.append(destination);
    }
    const row=append(el('article','studio-schedule-row'),body);
    if(summary.pending){const error=el('p','studio-error');error.setAttribute('role','alert');body.append(el('p','notice','Thông tin đăng đã lưu. Tệp đang chờ dọn; thử lại sẽ tiếp tục xóa job/tệp.'),error);
      const retry=button('Thử dọn job/tệp',async()=>{if(retry.disabled)return;retry.disabled=true;error.textContent='';try{await request('/api/publication-history/'+encodeURIComponent(entry.id)+'/cleanup',{method:'POST',body:JSON.stringify({confirm:true})});await loadLibrary();}catch(e){error.textContent=e.message;}finally{retry.disabled=false;}});row.append(retry);
    }return row;
  }
  // One tab per kind of video, with how many there are; the search and review filters work inside the tab.
  function libraryKinds(counts) {
    const kinds=el('div','studio-kind-tabs');kinds.setAttribute('role','tablist');kinds.setAttribute('aria-label','Thể loại video');
    for(const [value,label] of [['','Tất cả'],['story','Kể truyện'],['case','Vụ án'],['news','Tin tức'],['meme','Meme hài']]){
      const count=value?counts[value]||0:Object.values(counts).reduce((a,b)=>a+b,0);
      const tab=button('',()=>{if(state.library.style===value&&!state.storyBook)return;state.library.style=value;state.library.page=1;state.storyBook=null;state.picked.clear();loadLibrary();},'studio-kind-tab');
      append(tab,el('span','',label),el('b','',String(count)));tab.setAttribute('role','tab');tab.setAttribute('aria-selected',String(state.library.style===value));
      if(!count&&state.library.style!==value)tab.classList.add('is-empty');kinds.append(tab);}
    return kinds;
  }
  function pageSizeControl(label,value,options,change) {
    const wrapper=el('label','studio-page-size');const select=el('select');select.name='page_size';
    for(const n of options){const option=el('option','',String(n));option.value=String(n);option.selected=n===value;select.append(option);}
    select.onchange=()=>change(Number(select.value));wrapper.append(el('span','',label),select);return wrapper;
  }
  function keepFocus(root,run) {
    const focused=document.activeElement;const focusName=root.contains(focused)?focused.name:null;const selection=focusName&&typeof focused.selectionStart==='number'?focused.selectionStart:null;
    run();
    if(focusName){const replacement=root.querySelector('[name="'+focusName+'"]');replacement?.focus();if(selection!=null)replacement?.setSelectionRange?.(selection,selection);}
  }
  // Kể truyện: the books as small cards (Kho video lists 100+ episodes otherwise); a book opens its chapters in rows.
  async function loadStoryBooks(root,ticket) {
    let data;try{data=await request('/api/story-promo/books?page='+state.bookPage+'&page_size='+state.bookPageSize);}
    catch(error){if(ticket===state.request){libraryHeader(root);root.append(el('p','studio-error',error.message),button('Thử lại',()=>loadLibrary()));}return;}
    if(ticket!==state.request)return;
    keepFocus(root,()=>{
      libraryHeader(root);const filters=el('div','studio-filters');filters.append(filterControl('Tìm chương trong mọi truyện','q'));
      root.append(libraryKinds(state.kindCounts||{}),filters);
      const grid=el('div','st-books');
      if(!data.items.length)grid.append(empty('Chưa có truyện nào','Làm video ở Kể truyện, các bộ truyện sẽ hiện ở đây.',button('Mở Kể truyện',()=>navigate('story'))));
      for(const book of data.items){
        const card=button('',()=>{state.storyBook={title:book.title,book_id:book.book_id};state.library.page=1;state.picking=false;state.picked.clear();loadLibrary();},'st-book');
        card.setAttribute('aria-label','Mở truyện '+book.title);
        const cover=el('span','st-book-cover');if(book.cover){const img=el('img');img.src=localURL(book.cover);img.alt='';img.loading='lazy';cover.append(img);}else cover.append(el('span','','▷'));
        const parts=[book.videos+' video',book.posted?book.posted+' đã đăng':'',book.planned?book.planned+' đang hẹn':'',book.characters?book.characters+' nhân vật':''].filter(Boolean);
        append(card,cover,append(el('span','st-book-body'),el('strong','',book.title),el('small','',parts.join(' · '))));grid.append(card);
      }
      root.append(grid);
      const bar=pager(state.bookPage,data.total_pages||1,data.total+' truyện',page=>{state.bookPage=page;loadLibrary();});
      bar.prepend(pageSizeControl('Số truyện mỗi trang',state.bookPageSize,[12,24,48],n=>{state.bookPageSize=n;state.bookPage=1;loadLibrary();}));
      root.append(bar);
    });
  }
  function storyBookHead(book,total) {
    const head=el('div','st-book-head');
    append(head,button('← Các bộ truyện',()=>{state.storyBook=null;state.picking=false;state.picked.clear();loadLibrary();},'secondary'),
      append(el('div'),el('h3','',book.title),el('span','st-muted',total+' video, xếp theo số tập')));
    const cast=el('div','st-cast');cast.setAttribute('aria-label','Bộ nhân vật');
    if(book.book_id)request('/api/story-promo/books/'+encodeURIComponent(book.book_id)+'/cast').then(data=>{
      if(!data.characters?.length){cast.append(el('span','st-muted','Chưa có bộ nhân vật: tool lập khi làm ảnh bìa YouTube cho truyện này.'));return;}
      cast.append(el('strong','st-cast-label','Bộ nhân vật'));
      for(const person of data.characters){
        const src=person.portrait?'/api/story-promo/books/'+encodeURIComponent(book.book_id)+'/cast/'+person.id:null;
        const item=button('',()=>{const modal=dialog(person.name);modal.box.classList.add('st-cast-dialog');if(src){const img=el('img');img.src=src;img.alt=person.name;modal.box.append(img);}modal.box.append(el('p','',person.role||''),el('p','st-muted','Ngoại hình (lời tả dùng để vẽ): '+(person.look||'—')));},'st-cast-item');
        if(src){const img=el('img');img.src=src;img.alt='';img.loading='lazy';item.append(img);}else item.append(el('span','st-cast-empty','Chưa vẽ'));
        append(item,el('strong','',person.name),el('small','',person.role||''));cast.append(item);
      }
    }).catch(()=>{});
    return [head,cast];
  }
  async function loadLibrary() {if(state.libraryView==='history')return loadPublicationHistory();if(state.libraryView==='facebook')return loadFacebookReels();const root=$('#studio-library');const ticket=++state.request;
    const story=state.library.style==='story',searching=!!String(state.library.q||'').trim(),book=story&&!searching?state.storyBook:null;
    if(story&&!searching&&!book)return loadStoryBooks(root,ticket);
    try{const query={...state.library};if(book){query.project=book.title;query.sort='chapter';query.page_size=state.chapterPageSize;}
      const data=await request('/api/factory/videos?'+filterQuery(query));if(ticket!==state.request)return;state.libraryData=data;
      if(!book)state.kindCounts=data.counts||{};
      const rows=story&&(book||searching);
      keepFocus(root,()=>{
        libraryHeader(root);
        const filters=el('div','studio-filters');append(filters,filterControl(story?'Tìm chương trong mọi truyện':'Tìm kiếm','q'),filterControl('Duyệt video','review_state',[['','Tất cả'],['pending','Chưa duyệt'],['approved','Đã duyệt']]));
        root.append(libraryKinds(state.kindCounts||data.counts||{}));if(book)root.append(...storyBookHead(book,data.total||0));root.append(filters,pickBar(data.items||[]));
        const grid=el('div','studio-video-grid'+(rows?' is-rows':'')+(state.picking?' is-picking':''));if(!data.items?.length)grid.append(empty('Chưa có video phù hợp','Thành phẩm đã kiểm tra sẽ xuất hiện ở đây. Bạn có thể đổi bộ lọc hoặc tạo video mới.',button('Tạo video',()=>navigate('batch'))));for(const video of data.items||[])grid.append(videoCard(video,rows));root.append(grid);
        const pages=Math.max(1,data.total_pages||1);const bar=pager(state.library.page,pages,(data.total||0)+' video',page=>{state.library.page=page;loadLibrary();});
        if(book)bar.prepend(pageSizeControl('Số chương mỗi trang',state.chapterPageSize,[20,50,100],n=>{state.chapterPageSize=n;state.library.page=1;loadLibrary();}));
        root.append(bar);
      });
    }catch(error){if(ticket===state.request){libraryHeader(root);const message=el('p','studio-error',error.message);message.setAttribute('role','alert');root.append(message,button('Thử lại',()=>loadLibrary()));}}}
  document.addEventListener('click',event=>{for(const menu of document.querySelectorAll('details.studio-more[open]'))if(!menu.contains(event.target))menu.open=false;});
  function versionFileURL(video,version) {if(version?.drive)return version.url;return '/api/factory/videos/'+encodeURIComponent(video.job_id||video.id)+'/versions/'+encodeURIComponent(version.version_id||version.id)+'/file';}
  function openVideo(video,version) {
    const modal=dialog(video.title||'Video');modal.box.classList.add('studio-dialog-wide','studio-video-dialog');
    const portrait=version?versionFileURL(video,version):localURL(video.output_url),wide=video.wide_url&&localURL(video.wide_url);
    const formats=[portrait&&{label:'Dọc 9:16',src:portrait,cls:'portrait'},wide&&{label:'Ngang 16:9',src:wide,cls:'landscape'}].filter(Boolean);
    const preview=el('div','studio-video-preview'),figure=el('figure','video-cell');
    const player=el('video');player.controls=true;player.preload='metadata';player.setAttribute('aria-label','Xem video');
    const caption=el('span'),download=el('a','button secondary','Tải video');download.download='';
    append(figure,player,append(el('figcaption'),caption,download));
    const tabs=el('div','studio-video-formats');tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Định dạng video');
    const choose=format=>{player.pause();player.src=format.src;modal.box.dataset.format=format.cls;figure.className='video-cell '+format.cls;caption.textContent=format.label;download.href=format.src;download.textContent='Tải '+format.label;for(const tab of tabs.children)tab.setAttribute('aria-pressed',String(tab.dataset.format===format.cls));};
    for(const format of formats){const tab=button(format.label,()=>choose(format),'secondary');tab.dataset.format=format.cls;tabs.append(tab);}
    if(formats.length>1)preview.append(tabs);if(formats.length){preview.append(figure);choose(formats[0]);}
    modal.onClose=()=>player.pause();modal.box.append(preview);
    if(video.drive_files?.length){const drive=el('div','studio-drive-files');drive.append(el('p','notice','Video đã lưu trên Google Drive (đã xoá khỏi máy):'));for(const item of formatDriveRows(video.drive_files)){const row=el('div','studio-drive-row');const get=el('a','button secondary',item.label);get.href=item.file.download;get.download=item.file.name;row.append(get);if(item.showDriveLink&&item.file.link){const open=el('a','button secondary','Mở trên Drive');open.href=item.file.link;open.target='_blank';open.rel='noopener';row.append(open);}drive.append(row);}modal.box.append(drive);}
    if(typeof global.socialPanel==='function')modal.box.append(global.socialPanel({id:video.job_id||video.id}));
    modal.box.append(button('Đã đăng & dọn',()=>{modal.close();openPostedCleanup(video);}));
  }
  // Chọn nhiều: tick videos, then delete them together. The cards leave the screen at once; the server takes them off
  // the library in one quick step and removes their files afterwards in the background.
  function pick(id,card,on) {
    on=on??!state.picked.has(id);if(on)state.picked.add(id);else state.picked.delete(id);
    card.classList.toggle('is-picked',on);const box=card.querySelector('.studio-pick');if(box)box.checked=on;updatePickBar();
  }
  function updatePickBar() {const count=$('#studio-library .studio-pick-count');if(count)count.textContent=state.picked.size?'Đã chọn '+state.picked.size+' video':'Bấm vào video để chọn';const go=$('#studio-library .studio-pick-delete');if(go)go.disabled=!state.picked.size;}
  function pickBar(items) {
    const bar=el('div','studio-pick-bar');
    if(!state.picking){bar.append(button('Chọn nhiều',()=>{state.picking=true;state.picked.clear();loadLibrary();},'secondary'));return bar;}
    bar.classList.add('is-on');
    const all=button('Chọn cả trang',()=>{for(const card of document.querySelectorAll('#studio-library .studio-video-card'))pick(card.dataset.job,card,true);},'secondary');
    const go=button('Xóa đã chọn',()=>deletePicked(),'studio-danger studio-pick-delete');
    append(bar,el('span','studio-pick-count'),all,go,button('Xong',()=>{state.picking=false;state.picked.clear();loadLibrary();},'secondary'));
    queueMicrotask(updatePickBar);return bar;
  }
  function deletePicked() {
    const ids=[...state.picked];if(!ids.length)return;
    const modal=dialog('Xóa '+ids.length+' video');
    const filesLabel=el('label','studio-check');const files=el('input');files.type='checkbox';append(filesLabel,files,el('span','','Xóa luôn tệp video, ảnh, giọng đọc còn trên máy (không khôi phục được)'));
    modal.box.append(el('p','notice','Các video này rời Kho video và Đăng tự động ngay. Bản trên Drive vẫn giữ nguyên. Video còn lịch đăng hoặc đang chạy sẽ được giữ lại.'),filesLabel);
    const confirm=button('Xóa '+ids.length+' video',()=>{
      modal.close();
      for(const id of ids){const card=document.querySelector('#studio-library .studio-video-card[data-job="'+CSS.escape(id)+'"]');card?.remove();}
      state.picked.clear();updatePickBar();toast('Đã xóa '+ids.length+' video'+(files.checked?'; tệp trên máy đang được dọn ở chạy nền.':'.'));
      request('/api/jobs/delete-many',{method:'POST',body:JSON.stringify({job_ids:ids,delete_files:files.checked,confirm:true})}).then(result=>{
        const kept=Object.entries(result.refused||{});
        if(kept.length)toast(kept.length+' video chưa xóa được: '+kept[0][1]);
        loadLibrary();
      }).catch(error=>{toast('Chưa xóa được: '+error.message);loadLibrary();});
    },'studio-danger');
    append(modal.box,append(el('div','studio-dialog-actions'),button('Hủy',()=>modal.close()),confirm));
  }
  // Page buttons: first, last and the pages around the current one (1 … 4 5 [6] 7 8 … 12), with ← and →.
  function pager(page,pages,count,go) {
    const bar=el('nav','studio-pagination');bar.setAttribute('aria-label','Phân trang');
    const previous=button('←',()=>go(page-1),'secondary');previous.disabled=page<=1;previous.setAttribute('aria-label','Trang trước');
    const next=button('→',()=>go(page+1),'secondary');next.disabled=page>=pages;next.setAttribute('aria-label','Trang sau');
    const list=el('div','studio-pages');list.append(previous);
    const near=[1,pages,page-2,page-1,page,page+1,page+2];
    if(page-3===2)near.push(2);if(page+3===pages-1)near.push(pages-1);  // a gap of one page shows the page, not "…"
    const shown=[...new Set(near)].filter(n=>n>=1&&n<=pages).sort((a,b)=>a-b);
    let last=0;
    for(const n of shown){
      if(n-last>1)list.append(el('span','studio-pages-gap','…'));
      const node=button(String(n),()=>{if(n!==page)go(n);},n===page?'studio-page is-current':'studio-page');
      if(n===page)node.setAttribute('aria-current','page');node.setAttribute('aria-label','Trang '+n);list.append(node);last=n;
    }
    list.append(next);
    append(bar,list,el('span','studio-pages-count','Trang '+page+' / '+pages+' · '+count));return bar;
  }
  // Where a chapter stands on the channels: posted, planned (with its day) or not yet.
  function postedPill(video) {
    const items=Array.isArray(video.channels)?video.channels:[];
    if(items.some(c=>c.status==='published'))return el('span','st-pill is-ok','Đã đăng');
    const planned=items.filter(c=>['scheduled','scheduled_remote','processing','uploading'].includes(c.status)).map(c=>Date.parse(c.publish_at)).filter(Number.isFinite).sort((a,b)=>a-b);
    if(planned.length)return el('span','st-pill is-warn','Hẹn '+new Date(planned[0]).toLocaleString('vi-VN',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}));
    return el('span','st-pill','Chưa đăng');
  }
  function repaintCover(video) {
    return button('Vẽ lại ảnh bìa',async()=>{
      if(!global.confirm('Vẽ lại ảnh bìa YouTube của tập này? Giữ nguyên tiêu đề. Tool vẽ khi máy rảnh (không làm video nào) rồi tự thay trên YouTube nếu tập đã tải lên.'))return;
      try{await request('/api/story-promo/'+encodeURIComponent(video.job_id||video.id)+'/repaint',{method:'POST',body:'{}'});toast('Đã xếp vẽ lại ảnh bìa; tool vẽ khi máy rảnh.');}catch(error){toast(error.message);}
    });
  }
  function videoCard(video,row=false) {
    const id=video.job_id||video.id;const card=el('article','studio-video-card'+(row?' is-row':''));
    const versions=Array.isArray(video.versions)?video.versions:[];let version=versions.find(v=>v.approved)||versions[0];
    const thumb=el('button','studio-video-thumb');thumb.type='button';thumb.setAttribute('aria-label','Xem '+(video.title||'video'));thumb.onclick=()=>state.picking?pick(id,card):openVideo(video,version);
    card.dataset.job=id;
    if(state.picking){const box=el('input','studio-pick');box.type='checkbox';box.checked=state.picked.has(id);box.setAttribute('aria-label','Chọn '+(video.title||'video'));box.onchange=()=>pick(id,card,box.checked);card.append(box);card.classList.toggle('is-picked',box.checked);}
    const src=(video.promo_thumb||video.thumbnail)&&localURL(video.promo_thumb||video.thumbnail);if(src){const img=el('img');img.src=src;img.alt='';img.loading='lazy';thumb.append(img);}else thumb.append(el('span','','▷'));
    const badge=el('span');const length=el('span','studio-video-length',video.duration_seconds?clock(video.duration_seconds):'');append(thumb,badge,length);
    const meta=[video.project&&video.project!==video.title?video.project:'',filterStyleLabels[video.style]].filter(Boolean).join(' · ');
    // Rows (one book's chapters): "Tập N · <chapter>" without the book's name, and where the chapter is posted.
    const heading=row&&video.episode?'Tập '+video.episode+' · '+String(video.title||'').split(' · ').slice(-1)[0].replace(/^Chương [^:]+:\s*/,''):(video.title||'Video');
    const body=append(el('div','studio-video-body'),el('h3','',heading),row?postedPill(video):null,meta&&!row?el('div','studio-video-meta',meta):null);
    if(versions.length>1){const select=el('select');select.setAttribute('aria-label','Bản xuất của '+(video.title||'video'));for(const [i,v] of versions.entries()){const option=el('option','','Bản '+(versions.length-i)+(v.latest?' (mới nhất)':'')+(v.approved?' · đã duyệt':''));option.value=v.version_id||v.id;option.selected=v===version;select.append(option);}select.onchange=()=>{version=versions.find(v=>(v.version_id||v.id)===select.value);render();};body.append(select);}
    const actions=el('div','studio-video-actions');
    const render=()=>{
      const approved=version?.approved===true;badge.className='studio-state '+(approved?'completed':'pending');badge.textContent=approved?'Đã duyệt':'Chưa duyệt';
      actions.replaceChildren(button('Xem',()=>openVideo(video,version)));
      // "Đăng / hẹn giờ": opens the post form; a version not yet approved is approved first (posting it is the approval).
      const post=version?button('Đăng / hẹn giờ',async()=>{
        if(!version.approved){
          if(!global.confirm('Đăng bản video này? Tool sẽ ghi bản này là bản đã duyệt để đăng.'))return;
          try{await request('/api/factory/videos/'+encodeURIComponent(id)+'/approve',{method:'POST',body:JSON.stringify({version_id:version.version_id||version.id,sha256:version.sha256})});version.approved=true;render();}catch(error){toast(error.message);return;}
        }
        openSchedule({job_id:id,version_id:version.version_id||version.id,approved:true,title:video.title,style:video.style});
      },''):null;
      // "Dựng lại khung hình" needs no video file: it rebuilds from the kept narration and the same gameplay footage
      // (clips missing here come back from Drive by themselves), so a video already on Drive can be rebuilt too.
      const rerender=()=>button('Dựng lại khung hình',async()=>{
        if(!global.confirm('Dựng lại video này với khung hình, ảnh bìa, intro và kiểu nén hiện tại của truyện?\nGiữ nguyên lời kể, giọng đọc đã có và đúng đoạn gameplay cũ; bản cũ vẫn giữ.'))return;
        try{await request('/api/story/jobs/'+encodeURIComponent(id)+'/rerender',{method:'POST',body:'{}'});toast('Đã xếp hàng dựng lại. Xem ở Hàng đợi.');}catch(error){toast(error.message);}
      });
      if(version?.drive){badge.className='studio-state completed';badge.textContent='☁ Trên Drive';actions.append(post);if(version.drive_link){const open=el('a','button secondary','Mở trên Drive');open.href=version.drive_link;open.target='_blank';open.rel='noopener';actions.append(open);}actions.append(button('Đã đăng & dọn',()=>openPostedCleanup(video)));
        const more=el('details','studio-more');const list=el('div','studio-more-list');more.append(el('summary','','⋯'),list);more.querySelector('summary').setAttribute('aria-label','Thao tác khác');
        list.append(button('Chi tiết',()=>global.openProject(video.project||'Dự án mặc định',id)),button('Đăng bản ngắn',()=>openShort(video)));
        if(isStory(video))list.append(rerender());
        if(video.promo_thumb)list.append(repaintCover(video));
        list.append(button('Xóa',()=>openDeleteVideo(video,true),'secondary studio-danger'));actions.append(more);
        return;}
      if(post)actions.append(post);
      actions.append(button('Đã đăng & dọn',()=>openPostedCleanup(video)));
      const more=el('details','studio-more');const list=el('div','studio-more-list');more.append(el('summary','','⋯'),list);more.querySelector('summary').setAttribute('aria-label','Thao tác khác');
      list.append(button('Chi tiết',()=>global.openProject(video.project||'Dự án mặc định',id)),button('Đăng bản ngắn',()=>openShort(video)));
      if(isStory(video))list.append(rerender());
      if(video.promo_thumb)list.append(repaintCover(video));
      if(version){const pack=el('a','button secondary','Tải trọn bộ (video + phụ đề)');pack.href='/api/factory/videos/'+encodeURIComponent(id)+'/pack?'+filterQuery({version_id:version.version_id||version.id,include:'video,captions,sidecar'});pack.download='';list.append(pack);}
      if(video.style==='meme'){const edit=el('a','button secondary','Chỉnh sửa');edit.href='/meme-editor?job='+encodeURIComponent(id);list.append(edit);}else list.append(button('Chỉnh sửa',()=>global.openOptionalWorkspace?.(id)));
      list.append(button('Xóa',()=>openDeleteVideo(video),'secondary studio-danger'));actions.append(more);
    };
    render();append(body,actions);append(card,thumb,body);return card;
  }

  async function loadChannels(root) {
    if(!root)return;
    try {
      const data=await request('/api/publishing/channels');
      state.channels=Array.isArray(data)?data:data.items||[];state.channelDefaults=data.defaults||{};state.channelsAt=Date.now();state.calendarSignature=null;
      root.replaceChildren(el('h3','','Tài khoản đăng video'));
      const grid=el('div','studio-channel-grid');
      for(const channel of state.channels) {
        const card=el('div','studio-channel');
        append(card,el('h3','',channel.name||channel.platform||'Kênh đăng'),stateBadge(channel.connected===true?'connected':'blocked'),el('p','',channel.error||channel.message||(channel.connected?'Tài khoản đã kết nối.':'Cần kết nối tài khoản và cấp quyền đăng video.')));
        const real=String(channel.id||'').includes(':');
        card.querySelector('h3').before(el('small','st-label',channel.platform==='facebook'?'Facebook Page':channel.platform==='youtube'?'YouTube':channel.platform||''));
        if(real&&channel.platform==='youtube')card.append(el('small','st-muted','Mã kênh: '+channel.id.split(':')[1]));
        if(real&&root.id==='studioSettingsChannels')card.append(button('Gỡ kênh',async()=>{
          if(!global.confirm('Gỡ kênh "'+(channel.name||channel.id)+'" khỏi tool?\nKhông xoá gì trên YouTube/Facebook; muốn dùng lại thì bấm Kết nối.'))return;
          try{await request('/api/publishing/channels/'+encodeURIComponent(channel.id)+'/remove',{method:'POST',body:'{}'});toast('Đã gỡ kênh.');loadChannels(root);}catch(error){toast(error.message);}
        },'st-link'));
        grid.append(card);
      }
      if(!state.channels.some(channel=>channel.connected))root.append(el('p','notice','Chưa có kênh sẵn sàng đăng. Kết nối YouTube hoặc Facebook Page để bắt đầu.'));
      root.append(grid);
      const connected=state.channels.filter(channel=>channel.connected===true&&String(channel.id).includes(':'));
      if(root.id==='studioSettingsChannels'&&connected.length){
        // Each kind of video can go to its own channel: the post form picks it by itself (still changeable there).
        const box=el('div','st-defaults');box.append(el('small','st-label','Kênh mặc định khi đăng'));
        const platforms=[['youtube','YouTube · bản ngang'],['facebook','Facebook Reels · bản dọc']].filter(([p])=>connected.some(c=>c.platform===p));
        const table=el('div','st-default-table');table.style.setProperty('--cols',platforms.length);
        table.append(el('span',''),...platforms.map(([,label])=>el('small','st-muted',label)));
        for(const [style,label] of Object.entries(filterStyleLabels)){
          table.append(el('span','st-default-kind',label));
          for(const [platform,platformLabel] of platforms){
            const select=el('select');select.setAttribute('aria-label',platformLabel+' cho '+label);select.append(new Option('Không đăng',''));
            for(const channel of connected.filter(c=>c.platform===platform))select.append(new Option(channel.name||channel.id,channel.id));
            select.value=state.channelDefaults[style]?.[platform]||'';
            select.onchange=async()=>{const next=JSON.parse(JSON.stringify(state.channelDefaults||{}));next[style]={...(next[style]||{}),[platform]:select.value};
              try{const result=await request('/api/publishing/default-channels',{method:'PUT',body:JSON.stringify(next)});state.channelDefaults=result.defaults||{};toast('Đã lưu kênh cho '+label+'.');}
              catch(error){select.value=state.channelDefaults[style]?.[platform]||'';toast(error.message);}};
            table.append(select);
          }
        }
        box.append(table,el('p','st-muted','Khi bấm "Đăng / hẹn giờ", tool tick sẵn các kênh này: YouTube nhận bản ngang 16:9, Facebook nhận bản dọc làm Reels. Bỏ tick trong form nếu lần đó không muốn đăng.'));
        box.append(el('p','st-muted','Kết nối thêm kênh YouTube: bấm Kết nối YouTube, khi Google hỏi thì chọn đúng kênh (tài khoản thương hiệu).'));
        root.append(box);
      }
      if(root.id==='studioSettingsChannels')renderPublishingSetup(root,data);
      else root.append(button('Quản lý kết nối YouTube / Facebook Page',()=>navigate('settings')));
    } catch(error) {root.replaceChildren(el('h3','','Tài khoản đăng video'),el('p','studio-error',error.message),button('Thử lại',()=>loadChannels(root)));}
  }
  function renderPublishingSetup(root,data) {
    const youtube=el('details','studio-advanced');youtube.append(el('summary','','Kết nối YouTube'));
    youtube.append(el('p','notice','Đăng nhập Google để cấp quyền tải và lên lịch video trên kênh của bạn.'));
    if(!data.youtube_configured) {
      const form=el('form');const label=el('label','','File cấu hình ứng dụng Google (.json)');label.htmlFor='studioYoutubeConfig';
      const file=el('input');file.id='studioYoutubeConfig';file.type='file';file.accept='.json,application/json';file.required=true;
      const error=el('p','studio-error');error.setAttribute('role','alert');const save=el('button','','Lưu cấu hình YouTube');save.type='submit';
      append(form,label,file,el('p','notice','Dùng ứng dụng OAuth của bạn trong Google Cloud. Cấu hình chỉ được lưu trên máy này.'),error,save);
      if(data.callback_url)form.append(el('p','notice','Địa chỉ chuyển hướng: '+data.callback_url));
      form.onsubmit=async event=>{event.preventDefault();error.textContent='';save.disabled=true;try{let client;try{client=JSON.parse(await file.files[0].text());}catch{throw Error('File cấu hình Google chưa đúng định dạng JSON.');}await request('/api/publishing/youtube/config',{method:'POST',body:JSON.stringify({client_json:client})});file.value='';await loadChannels(root);toast('Đã lưu cấu hình. Bạn có thể kết nối YouTube.');}catch(e){error.textContent=e.message;}finally{save.disabled=false;}};
      youtube.append(form);
    } else {
      const error=el('p','studio-error');error.setAttribute('role','alert');const connect=button('Đăng nhập và kết nối YouTube',async()=>{connect.disabled=true;error.textContent='';try{const result=await request('/api/publishing/youtube/connect',{method:'POST',body:'{}'});const url=new URL(result.url);if(url.protocol!=='https:'||url.hostname!=='accounts.google.com')throw Error('Không nhận được địa chỉ đăng nhập Google hợp lệ.');const link=el('a','button','Mở Google để cấp quyền');link.href=url.href;link.target='_blank';link.rel='noopener';connect.replaceWith(link);link.click();}catch(e){error.textContent=e.message;}finally{connect.disabled=false;}});
      append(youtube,connect,error,button('Kiểm tra kết nối',()=>loadChannels(root)));
    }
    const facebook=el('details','studio-advanced');facebook.append(el('summary','','Kết nối Facebook Page'));
    const form=el('form');const pageLabel=el('label','','ID Facebook Page');pageLabel.htmlFor='studioFacebookPage';const page=el('input');page.id='studioFacebookPage';page.required=true;page.autocomplete='off';page.inputMode='numeric';page.placeholder='ID trang bạn quản lý';
    const tokenLabel=el('label','','Mã truy cập của Page');tokenLabel.htmlFor='studioFacebookToken';const token=el('input');token.id='studioFacebookToken';token.type='password';token.required=true;token.autocomplete='new-password';
    const error=el('p','studio-error');error.setAttribute('role','alert');const submit=el('button','','Xác nhận và kết nối Page');submit.type='submit';
    append(form,el('p','notice','Dùng mã truy cập của Facebook Page có quyền đăng video. Thông tin kết nối được lưu trên máy này.'),pageLabel,page,tokenLabel,token,error,submit);
    form.onsubmit=async event=>{event.preventDefault();error.textContent='';submit.disabled=true;const secret=token.value;try{await request('/api/publishing/facebook/connect',{method:'POST',body:JSON.stringify({page_id:page.value.trim(),access_token:secret})});token.value='';await loadChannels(root);toast('Đã xác nhận kết nối Facebook Page.');}catch(e){error.textContent=String(e.message).split(secret).join('[đã ẩn]');}finally{token.value='';submit.disabled=false;}};
    facebook.append(form);append(root,youtube,facebook);
  }
  function shortDate(date,year) {return String(date.getDate()).padStart(2,'0')+'/'+String(date.getMonth()+1).padStart(2,'0')+(year?'/'+date.getFullYear():'');}
  function channelStrip() {
    const strip=el('div','studio-channel-strip');
    for(const channel of state.channels)strip.append(el('span','studio-channel-pill '+(channel.connected===true?'ok':'off'),(channel.name||channel.platform||'Kênh')+(channel.connected===true?' · đã kết nối':' · chưa kết nối')));
    if(!state.channels.length||state.channels.some(channel=>channel.connected!==true))strip.append(button('Kết nối kênh',()=>navigate('settings')));
    return strip;
  }
  async function loadCalendar() {const root=$('#studio-calendar');try{
      const data=await request('/api/publishing/schedules');const schedules=Array.isArray(data)?data:data.items||[];
      // Channel state changes rarely; refresh it every minute instead of on every 5-second poll.
      if(!state.channelsAt||Date.now()-state.channelsAt>60000){try{const channels=await request('/api/publishing/channels');state.channels=Array.isArray(channels)?channels:channels.items||[];state.channelsAt=Date.now();}catch{}}
      const signature=JSON.stringify([schedules,state.channels.map(c=>[c.id,c.connected,c.name]),state.scheduleView,dayKey(state.week)]);
      if(signature===state.calendarSignature&&root.querySelector('.studio-calendar-toolbar'))return;state.calendarSignature=signature;state.schedules=schedules;
      root.replaceChildren(pageHeader('Lịch đăng','Giờ Việt Nam (UTC+7)',button('+ Lên lịch video',()=>navigate('library'))),channelStrip());
      const week=weekDays(state.week);const toolbar=el('div','studio-calendar-toolbar');const controls=el('div','row');
      append(controls,button('←',()=>shiftWeek(-7)),button('Hôm nay',()=>{state.week=new Date();loadCalendar();}),button('→',()=>shiftWeek(7)),el('span','muted',shortDate(week[0])+' – '+shortDate(week[6],true)));
      controls.querySelector('button').setAttribute('aria-label','Tuần trước');controls.querySelectorAll('button')[2].setAttribute('aria-label','Tuần sau');
      const modes=el('div','row');for(const [value,label] of [['week','Tuần'],['list','Danh sách']]){const node=button(label,()=>{state.scheduleView=value;loadCalendar();});node.setAttribute('aria-pressed',String(state.scheduleView===value));modes.append(node);}
      append(toolbar,controls,modes);root.append(toolbar);
      if(schedules.some(item=>['scheduled','publishing','blocked'].includes(item.state)&&Date.parse(item.publish_at||item.scheduled_at)>Date.now()))root.append(el('p','notice','Giữ máy bật và ứng dụng chạy để video được gửi đúng giờ.'));
      const filtered=schedules.filter(item=>{const key=localDay(item.scheduled_at||item.publish_at);return week.some(date=>dayKey(date)===key);});
      const calendar=el('div','studio-calendar-week');calendar.hidden=state.scheduleView!=='week';for(const date of week){const day=el('section','studio-calendar-day'+(dayKey(date)===localDay(new Date().toISOString())?' today':''));append(day,append(el('h3'),el('span','',date.toLocaleDateString('vi-VN',{weekday:'short'})),el('strong','',date.getDate())));for(const item of filtered.filter(i=>localDay(i.scheduled_at||i.publish_at)===dayKey(date))){const event=button('',()=>scheduleDetail(item),'studio-calendar-event');append(event,el('time','',prettyDate(item.scheduled_at||item.publish_at).split(' ')[0]),el('span','',item.title||item.video_title||'Video'),stateBadge(item.state||item.status));event.classList.add('is-'+(item.state||item.status||'scheduled'));day.append(event);}calendar.append(day);}root.append(calendar);
      const list=el('div','studio-schedule-list'+(state.scheduleView==='week'?' studio-calendar-list-mobile':''));if(state.scheduleView==='week')list.style.display='none';if(!filtered.length)list.append(empty('Tuần này chưa có lịch đăng','Bấm "Đăng / hẹn giờ" trên video trong Kho video, hoặc tạo Đăng tự động bên dưới.'));for(const item of filtered.sort((a,b)=>Date.parse(a.publish_at)-Date.parse(b.publish_at)))list.append(scheduleRow(item));root.append(list);
      root.append(plansSection());
    }catch(error){errorNode(root,error);}}
  function dayKey(date) {return date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0');}
  function localDay(value) {try{return new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Ho_Chi_Minh',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(value));}catch{return '';}}
  function weekDays(value) {const local=localDay(value.toISOString());const start=new Date(local+'T12:00:00');start.setDate(start.getDate()-((start.getDay()+6)%7));return Array.from({length:7},(_,index)=>{const date=new Date(start);date.setDate(start.getDate()+index);return date;});}
  function shiftWeek(delta) {state.week.setDate(state.week.getDate()+delta);loadCalendar();}
  function scheduleRow(item) {const channel=state.channels.find(c=>c.id===item.channel_id);const body=append(el('div'),el('h3','',item.title||item.video_title||'Video đã lên lịch'),el('p','',prettyDate(item.scheduled_at||item.publish_at)+' · '+(channel?.name||channel?.platform||item.platform||'Kênh đăng')),stateBadge(item.state||item.status));if(item.message||item.error)body.append(el('p','studio-error',item.message||item.error));const row=append(el('article','studio-schedule-row'),body,button('Chi tiết',()=>scheduleDetail(item)));return row;}
  const postedSending = new Set();
  function openPostedCleanup(video) {
    const id=video.job_id||video.id,modal=dialog('Đã đăng & dọn'),form=el('form'),error=el('p','studio-error');error.setAttribute('role','alert');
    modal.box.append(el('p','notice','Xác nhận “'+(video.title||'Video')+'” đã đăng. Lưu vào Sổ đăng và xóa vĩnh viễn job cùng video, ảnh, lời đọc trên ổ đĩa.'),form);
    const note=el('p','notice');note.hidden=true;
    const submit=el('button','studio-danger','Đã đăng & dọn');submit.type='submit';
    append(form,note,error,append(el('div','studio-dialog-actions'),button('Hủy',()=>modal.close()),submit));
    let pending=null;
    const lock=()=>{note.hidden=false;note.textContent='Thử lại sẽ dùng đúng yêu cầu đã lưu để tránh ghi hoặc xóa trùng.';};
    try{const saved=JSON.parse(global.localStorage.getItem(postedReceiptKey(id))||'null');if(saved?.key&&typeof saved.identity==='string'&&JSON.parse(saved.identity)?.confirm===true){pending=saved;lock();}}
    catch{/* An invalid unsent receipt is replaced on explicit confirmation. */}
    form.onsubmit=async event=>{
      event.preventDefault();if(postedSending.has(id)||submit.disabled)return;error.textContent='';submit.disabled=true;submit.textContent='Đang dọn…';postedSending.add(id);
      try{
        const payload=pending?JSON.parse(pending.identity):postedCleanupPayload(video);
        pending=postedCleanupRequest(global.localStorage,id,payload);lock();note.textContent='Đang lưu Sổ đăng và dọn job/tệp, vui lòng chờ…';
        const result=await postedCleanupWithRecovery(id,pending,message=>{note.textContent=message;});
        if(result.ok!==true||!result.entry?.id)throw Error('Chưa xác nhận được kết quả. Hãy thử lại để kiểm tra cùng yêu cầu.');
        try{global.localStorage.removeItem(postedReceiptKey(id));}catch{}
        modal.close();toast(result.cleanup_pending?'Đã lưu Sổ đăng; một số tệp đang chờ dọn.':'Đã lưu Sổ đăng và xóa job/tệp.');
        await Promise.allSettled([()=>loadLibrary(),()=>refreshQueueBadge()].map(refresh=>Promise.resolve().then(refresh)));
      }catch(e){error.textContent=e.message;if(e.status===422){try{global.localStorage.removeItem(postedReceiptKey(id));pending=null;note.hidden=true;}catch{}}}
      finally{postedSending.delete(id);submit.disabled=false;submit.textContent='Đã đăng & dọn';}
    };
  }
  // Bản ngắn: tool picks the most gripping 45–88 s (ChatGPT, from the subtitles), cuts the vertical copy and posts it
  // as a Facebook Reel / YouTube Short pointing to the full video. Making and posting run in the background.
  async function openShort(video) {
    const id=video.job_id||video.id,modal=dialog('Đăng bản ngắn');const status=el('div','notice','Đang xem bản ngắn…');const error=el('p','studio-error');error.setAttribute('role','alert');
    modal.box.append(el('p','',video.title||'Video'),status);
    const show=data=>{status.replaceChildren();
      if(data.short){const s=data.short;status.append(el('p','','Bản ngắn: "'+s.title+'" · '+clock(s.seconds)+' (từ '+clock(s.start)+' của video gốc, '+(s.chosen_by==='chatgpt'?'ChatGPT chọn':'đoạn mở đầu')+').'));
        const link=el('a','button secondary','Xem bản ngắn');link.href=data.file_url;link.target='_blank';link.rel='noopener';status.append(link);}
      else status.append(el('p','','Chưa có bản ngắn. Tool sẽ nhờ ChatGPT chọn đoạn gay cấn nhất rồi cắt, trong lúc không có video nào đang dựng.'));
      if(data.waiting)status.append(el('p','st-muted','Đang chờ làm/đăng: '+data.waiting+' lượt.'));
      if(data.error)status.append(el('p','studio-error','Lần trước chưa được: '+data.error));};
    try{show(await request('/api/shorts/'+encodeURIComponent(id)));}catch(e){status.textContent=e.message;}
    try{const data=await request('/api/publishing/channels');state.channels=data.items||[];}catch{}
    const form=el('form','st-post');const boxes=[];const channelBox=el('div','st-post-channels');
    for(const channel of state.channels.filter(c=>c.connected===true&&String(c.id).includes(':'))){const input=el('input');input.type='checkbox';
      channelBox.append(append(el('label','st-post-channel'),input,append(el('span'),el('strong','',channel.name||channel.id),el('small','',channel.platform==='facebook'?'Facebook Reels':'YouTube Shorts'))));boxes.push({input,channel});}
    const time=el('input');time.type='datetime-local';time.required=true;const pad=n=>String(n).padStart(2,'0');const d=new Date(Date.now()+30*60000);
    time.value=`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const go=el('button','','Làm và đăng bản ngắn');go.type='submit';
    append(form,append(el('div','st-post-field'),el('span','','Đăng lên'),channelBox),append(el('label','st-post-field'),el('span','','Giờ đăng (giờ Việt Nam)'),time),error,go);modal.box.append(form);
    form.onsubmit=async event=>{event.preventDefault();error.textContent='';const channels=boxes.filter(b=>b.input.checked).map(b=>b.channel.id);
      if(!channels.length){error.textContent='Tick ít nhất một kênh.';return;}go.disabled=true;
      try{show(await request('/api/shorts/'+encodeURIComponent(id)+'/post',{method:'POST',body:JSON.stringify({channels,publish_at:time.value+':00+07:00'})}));toast('Đã giao: tool làm bản ngắn rồi xếp lịch, xem ở Lịch đăng.');}
      catch(e){error.textContent=e.message;}finally{go.disabled=false;}};
  }
  function openDeleteVideo(video,onDrive) {const modal=dialog('Xóa video');const id=video.job_id||video.id;modal.box.append(el('p','notice',video.title||'Video'));
    if(onDrive)modal.box.append(el('p','notice','Bản trên Drive vẫn giữ nguyên; tool chỉ bỏ video này khỏi Kho video và Đăng tự động.'));
    const filesLabel=el('label','studio-check');const files=el('input');files.type='checkbox';files.id='studioDeleteFiles';append(filesLabel,files,el('span','','Xóa luôn tệp video, ảnh, giọng đọc trên ổ đĩa (không khôi phục được)'));
    const note=el('p','notice','Không tích: video chỉ bị ẩn khỏi Kho video, Hàng đợi và dự án; tệp vẫn còn trong thư mục xuất.');const error=el('p','studio-error');error.setAttribute('role','alert');
    const confirm=button('Xóa video',async()=>{confirm.disabled=true;error.textContent='';try{const result=await request('/api/jobs/'+encodeURIComponent(id)+'/delete',{method:'POST',body:JSON.stringify({delete_files:files.checked,confirm:true})});modal.close();toast(result.files_deleted?(result.cleanup_pending?'Đã xóa video; một số tệp đang bận sẽ được dọn sau.':'Đã xóa video và tệp.'):'Đã ẩn video khỏi kho; tệp vẫn được giữ.');await loadLibrary();}catch(err){error.textContent=err.message;confirm.disabled=false;}},'studio-danger');
    files.onchange=()=>{confirm.textContent=files.checked?'Xóa video và tệp':'Xóa video';};
    append(modal.box,filesLabel,note,error,append(el('div','studio-dialog-actions'),button('Hủy',()=>modal.close()),confirm));}
  function dialog(title) {const backdrop=el('div','studio-dialog');const box=el('section','studio-dialog-box');box.setAttribute('role','dialog');box.setAttribute('aria-modal','true');const heading=el('h2','',title);heading.id='studioDialogTitle';box.setAttribute('aria-labelledby',heading.id);const focus=document.activeElement;const modal={box};const close=()=>{modal.onClose?.();backdrop.remove();document.removeEventListener('keydown',key);focus?.focus();};const key=event=>{if(event.key==='Escape')close();if(event.key==='Tab'){const nodes=[...box.querySelectorAll('button,input,select,textarea,a[href]')].filter(n=>!n.disabled);if(!nodes.length)return;const first=nodes[0],last=nodes.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}}};document.addEventListener('keydown',key);backdrop.onclick=event=>{if(event.target===backdrop)close();};const closeButton=button('×',close);closeButton.setAttribute('aria-label','Đóng');box.append(append(el('header'),heading,closeButton));backdrop.append(box);document.body.append(backdrop);closeButton.focus();modal.close=close;return modal;}
  async function openSchedule(video) {
    // One form, several channels: each ticked channel gets its own schedule.
    // YouTube receives the landscape 16:9 copy, a Facebook Page receives the vertical copy as a Reel.
    if(!video.approved){toast('Duyệt đúng bản video trước khi lên lịch.');return;}
    const modal=dialog('Đăng video');modal.box.append(el('p','notice',video.title||'Bản video đã duyệt'));
    const form=el('form','st-post');const error=el('p','studio-error');error.setAttribute('role','alert');modal.box.append(form);
    const field=(text,input)=>append(el('label','st-post-field'),el('span','',text),input);
    const channelBox=el('div','st-post-channels');
    const time=el('input');time.type='datetime-local';time.required=true;time.setAttribute('aria-label','Thời gian đăng');
    const pad=n=>String(n).padStart(2,'0');
    const soonest=button('Sớm nhất',()=>{const d=new Date(Date.now()+10*60000);d.setSeconds(0,0);time.value=`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;},'secondary');
    soonest.title='Khoảng 10 phút nữa: tool gửi video ngay; YouTube công khai đúng giờ này, Facebook đăng khi tới giờ.';
    const titleInput=el('input');titleInput.maxLength=100;titleInput.required=true;titleInput.value=video.title||'';
    const ytDesc=el('textarea');ytDesc.maxLength=5000;ytDesc.rows=6;const tagsInput=el('input');tagsInput.placeholder='truyện audio, ngôn tình, trọng sinh';
    const fbCaption=el('textarea');fbCaption.maxLength=5000;fbCaption.rows=6;
    const ytBox=append(el('fieldset','st-post-platform'),el('legend','','YouTube · bản ngang 16:9'),field('Mô tả',ytDesc),field('Tag · cách nhau bằng dấu phẩy',tagsInput));
    // Facebook check: words that can cost reach, monetisation or a strike, with softer phrases one click away.
    const fbCheck=el('div','st-fbcheck');let fbVerdict='safe',fbTimer=null,fbSeq=0;
    const levelText={fix:'Nên sửa',review:'Nên xem lại',note:'Lưu ý'};
    const runCheck=async()=>{const seq=++fbSeq;let result;try{result=await request('/api/publishing/facebook-check',{method:'POST',body:JSON.stringify({text:fbCaption.value})});}catch{return;}
      if(seq!==fbSeq)return;fbVerdict=result.verdict;
      const head=el('div','st-fbcheck-head');head.append(el('span','st-pill '+(result.verdict==='fix'?'is-bad':result.verdict==='review'?'is-warn':'is-ok'),result.verdict==='fix'?'Nên sửa trước khi đăng':result.verdict==='review'?'Nên xem lại':'Ổn với Facebook'));
      head.append(el('small','st-muted','Bảng từ tham khảo từ 2 bản nghiên cứu; Facebook xét cả ngữ cảnh.'));
      const list=el('div','st-fbcheck-list');
      for(const issue of result.issues){
        const row=el('div','st-fbcheck-item is-'+issue.level);
        row.append(append(el('div'),el('strong','',issue.text),el('span','st-muted',' · '+levelText[issue.level]+' · '+issue.label)));
        if(issue.replace?.length){const fixes=el('div','st-fbcheck-fixes');for(const option of issue.replace){fixes.append(button(option,()=>{
          const chars=[...fbCaption.value];const start=chars.slice(0,issue.start).join('').length,end=chars.slice(0,issue.end).join('').length;
          if(fbCaption.value.slice(start,end)!==issue.text){runCheck();return;}
          fbCaption.value=fbCaption.value.slice(0,start)+option+fbCaption.value.slice(end);fbCaption.dataset.edited='true';runCheck();},'secondary'));}row.append(fixes);}
        list.append(row);
      }
      fbCheck.replaceChildren(head,list);};
    fbCaption.addEventListener('input',()=>{clearTimeout(fbTimer);fbTimer=setTimeout(runCheck,500);});
    const fbBox=append(el('fieldset','st-post-platform'),el('legend','','Facebook Reels · bản dọc'),field('Lời đăng',fbCaption),fbCheck);
    for(const node of [titleInput,ytDesc,tagsInput,fbCaption])node.addEventListener('input',event=>{if(event.isTrusted)node.dataset.edited='true';});
    // Honest labelling: YouTube gets the "altered or synthetic content" flag (AI voice and pictures).
    const aiLabel=el('input');aiLabel.type='checkbox';aiLabel.checked=true;
    const aiBox=append(el('label','st-post-channel st-ai-label'),aiLabel,append(el('span'),el('strong','','Gắn nhãn nội dung AI'),
      el('small','','YouTube: bật mục "Nội dung bị thay đổi hoặc tổng hợp".')));
    // Facebook, case videos: a plain note that the post retells a case and does not glorify violence (placed before the hashtags).
    const caseNote=video.style==='case'?'Bài đăng thuật lại vụ án, không cổ suý bạo lực. Khán thính giả vui lòng cân nhắc trước khi xem.':'';
    const withAiNote=text=>{const clean=String(text||'').split('\n').filter(line=>!caseNote||line.trim()!==caseNote).join('\n').replace(/\n{3,}/g,'\n\n').trim();
      if(!caseNote)return clean;const parts=clean.split('\n\n');const tagsAtEnd=parts.length>1&&/^#/.test(parts[parts.length-1].trim());
      if(tagsAtEnd)parts.splice(parts.length-1,0,caseNote);else parts.push(caseNote);return parts.join('\n\n');};
    const submit=el('button','','Lưu lịch đăng');submit.type='submit';
    append(form,el('span','st-post-label','Đăng lên'),channelBox,field('Thời gian đăng · Giờ Việt Nam (UTC+7)',append(el('div','studio-schedule-time'),time,soonest)),
      field('Tiêu đề',titleInput),aiBox,ytBox,fbBox,el('p','notice','Máy cần bật và tool cần chạy để gửi video đúng giờ.'),error,submit);
    let social=null;const boxes=[];
    const chosen=()=>boxes.filter(item=>item.input.checked).map(item=>item.channel);
    const sync=()=>{const platforms=new Set(chosen().map(c=>c.platform));ytBox.hidden=!platforms.has('youtube');const fbWasHidden=fbBox.hidden;fbBox.hidden=!platforms.has('facebook');if(fbWasHidden&&!fbBox.hidden)runCheck();
      const count=chosen().length;submit.textContent=count>1?`Lưu ${count} lịch đăng`:'Lưu lịch đăng';};
    const fill=()=>{if(!social||social.state!=='ready')return;const yt=social.youtube||{},fb=social.facebook||{};
      if(!titleInput.dataset.edited&&yt.title)titleInput.value=yt.title;
      if(!tagsInput.dataset.edited)tagsInput.value=(yt.tags||[]).join(', ');
      if(!ytDesc.dataset.edited){const tags=(yt.tags||[]).map(t=>'#'+String(t).replace(/[\s#]+/g,'')).filter(h=>h.length>1&&!String(yt.description||'').includes(h)).slice(0,5).join(' ');ytDesc.value=[yt.description,tags].filter(Boolean).join('\n\n');}
      if(!fbCaption.dataset.edited)fbCaption.value=withAiNote([fb.caption,(fb.hashtags||[]).filter(h=>!String(fb.caption||'').includes(h)).join(' ')].filter(Boolean).join('\n\n'));
      if(!fbBox.hidden)runCheck();};
    request('/api/jobs/'+encodeURIComponent(video.job_id)+'/social').then(data=>{social=data;fill();}).catch(()=>{});
    try{
      const data=await request('/api/publishing/channels');state.channels=Array.isArray(data)?data:data.items||data.channels||[];state.channelDefaults=data.defaults||{};
      const preferred=Object.values(state.channelDefaults[video.style]||{});
      for(const channel of state.channels.filter(c=>String(c.id).includes(':'))){
        const input=el('input');input.type='checkbox';input.disabled=channel.connected!==true;input.checked=!input.disabled&&preferred.includes(channel.id);input.onchange=sync;
        const kind=channel.connected!==true?'Cần kết nối lại':channel.platform==='youtube'?'YouTube · bản ngang 16:9':'Facebook Reels · bản dọc';
        channelBox.append(append(el('label','st-post-channel'),input,append(el('span'),el('strong','',channel.name||channel.id),el('small','',kind))));boxes.push({input,channel});
      }
      if(!boxes.some(item=>item.input.checked)){const first=boxes.find(item=>!item.input.disabled);if(first)first.input.checked=true;}
      if(!boxes.length){submit.disabled=true;error.textContent='Chưa có kênh đăng. Mở Cài đặt để kết nối tài khoản.';form.append(button('Mở cài đặt',()=>{modal.close();navigate('settings');}));}
      sync();
    }catch(e){error.textContent=e.message;submit.disabled=true;}
    const keys={};
    form.onsubmit=async event=>{
      event.preventDefault();if(form.dataset.sending==='true')return;error.textContent='';
      const targets=chosen();if(!targets.length){error.textContent='Tick ít nhất một kênh.';return;}
      if(targets.some(c=>c.platform==='facebook')){await runCheck();if(fbVerdict==='fix'&&!global.confirm('Lời đăng Facebook còn chỗ "Nên sửa" (từ có thể bị gỡ bài hoặc chữ viết che). Vẫn lưu lịch đăng?'))return;}
      submit.disabled=true;form.dataset.sending='true';const done=[],failed=[];
      for(const channel of targets){
        const youtube=channel.platform==='youtube';
        try{
          const tags=youtube?tagsInput.value.split(',').map(t=>t.replace(/#/g,'').trim()).filter(Boolean):[];
          const payload=schedulePayload({...video,title:titleInput.value.trim()},{channel_id:channel.id,publish_at:time.value+':00+07:00',caption:youtube?ytDesc.value:fbCaption.value,tags,ai_label:aiLabel.checked});
          const storage={getItem:()=>keys[channel.id]||null,setItem:(_key,value)=>{keys[channel.id]=value;}};const pending=pendingRequest(storage,payload);
          await request('/api/publishing/schedules',{method:'POST',headers:{'Idempotency-Key':pending.key},body:pending.identity});
          done.push(channel);const item=boxes.find(b=>b.channel===channel);item.input.checked=false;item.input.disabled=true;item.input.closest('label').classList.add('is-done');
        }catch(e){failed.push((channel.name||channel.id)+': '+e.message);}
      }
      delete form.dataset.sending;submit.disabled=false;sync();
      if(!failed.length){modal.close();navigate('calendar');toast(done.length>1?`Đã lưu ${done.length} lịch đăng.`:'Đã lưu lịch đăng.');}
      else error.textContent=(done.length?`Đã lưu ${done.length} kênh. `:'')+'Chưa lưu được: '+failed.join(' · ');
    };
  }
  // --- Đăng tự động: plans that keep the calendar filled with the next finished videos ------------------------
  const DAY_NAMES=['T2','T3','T4','T5','T6','T7','CN'];
  function plansSection() {
    if(!state.plansBox){state.plansBox=el('section','st-plans');loadPlans();setInterval(()=>{if(state.page==='calendar'&&!document.hidden)loadPlans();},60000);}
    return state.plansBox;
  }
  async function loadPlans(run=false) {
    const box=state.plansBox;if(!box)return;
    let data;try{data=run?await request('/api/publishing/plans/run',{method:'POST',body:'{}'}):await request('/api/publishing/plans');}catch(error){box.replaceChildren(el('p','studio-error',error.message));return;}
    if(run){toast(data.scheduled?`Đã xếp thêm ${data.scheduled} lịch đăng.`:'Không có lịch mới để xếp.');state.calendarSignature=null;loadCalendar();}
    if(data.projects)state.planProjects=data.projects;
    const channelName=id=>{const c=state.channels.find(x=>x.id===id);return c?(c.platform==='facebook'?'Facebook ':'YouTube ')+(c.name||id).split(' · ')[0]:id;};
    const head=append(el('div','st-plans-head'),append(el('div'),el('h2','','Đăng tự động'),el('p','st-muted','Tool tự lấy video kế tiếp đã làm xong (truyện theo thứ tự chương) và xếp lịch trước tối đa 2 ngày, với tiêu đề, lời đăng và nhãn giống khi bạn đăng tay.')),
      append(el('div','st-actions'),button('Xếp lịch ngay',()=>loadPlans(true),'secondary'),button('+ Kế hoạch mới',()=>openPlan(),'')));
    const list=el('div','st-plan-list');
    for(const plan of data.items){
      const card=el('article','st-plan'+(plan.enabled?'':' is-off'));
      const days=plan.days.length===7?'mỗi ngày':plan.days.map(d=>DAY_NAMES[d]).join(', ');
      const facts=[filterStyleLabels[plan.style]||plan.style,plan.project||'mọi dự án',plan.times.join(', ')+' · '+days,plan.channels.map(channelName).join(' + ')].join(' · ');
      const top=append(el('div','st-plan-top'),append(el('div'),el('strong','',plan.name),el('small','st-muted',facts)),el('span','st-pill '+(plan.enabled?'is-ok':''),plan.enabled?'Đang bật':'Đang tắt'));
      const body=[top,el('small','st-muted',`${plan.waiting} video sẵn sàng chờ đăng`+(plan.ai_label?' · gắn nhãn AI':''))];
      if(plan.note)body.push(el('p','st-plan-note',plan.note));
      if(plan.upcoming.length){const ul=el('ul','st-plan-slots');for(const slot of plan.upcoming)ul.append(append(el('li'),el('time','',new Date(slot.slot_at*1000).toLocaleString('vi-VN',{weekday:'short',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})),el('span','',slot.title)));body.push(ul);}
      if(plan.skipped.length){const more=el('details','st-help');more.append(el('summary','',`${plan.skipped.length} video bị bỏ qua`));for(const skip of plan.skipped)more.append(el('p','',`${skip.title}: ${skip.reason}`));body.push(more);}
      const toggle=button(plan.enabled?'Tắt':'Bật',async()=>{try{await request('/api/publishing/plans/'+plan.id,{method:'PUT',body:JSON.stringify({...planBody(plan),enabled:!plan.enabled})});loadPlans();}catch(error){toast(error.message);}},'secondary');
      const remove=button('Xoá',async()=>{if(!global.confirm('Xoá kế hoạch "'+plan.name+'"? Các lịch đăng đã xếp vẫn giữ trong lịch (huỷ ở đó nếu cần).'))return;await request('/api/publishing/plans/'+plan.id,{method:'DELETE'});loadPlans();},'st-link');
      body.push(append(el('div','st-actions'),button('Sửa',()=>openPlan(plan),'secondary'),toggle,remove));
      card.append(...body);list.append(card);
    }
    if(!data.items.length)list.append(el('p','st-muted','Chưa có kế hoạch nào. Ví dụ: Kể truyện · Trọng Sinh · 19:00 mỗi ngày · YouTube Tôi Đọc Truyện + Facebook.'));
    box.replaceChildren(head,list);
  }
  function planBody(plan) {return {name:plan.name,style:plan.style,project:plan.project,channels:plan.channels,times:plan.times,days:plan.days,enabled:plan.enabled,ai_label:plan.ai_label,shorts:!!plan.shorts};}
  async function openPlan(plan=null) {
    const modal=dialog(plan?'Sửa kế hoạch đăng':'Kế hoạch đăng mới');const form=el('form','st-post');const error=el('p','studio-error');error.setAttribute('role','alert');
    const field=(text,input)=>append(el('label','st-post-field'),el('span','',text),input);
    try{const data=await request('/api/publishing/channels');state.channels=data.items||[];state.channelDefaults=data.defaults||{};}catch{}
    const name=el('input');name.maxLength=120;name.placeholder='Ví dụ: Trọng Sinh mỗi tối';name.value=plan?.name||'';
    const style=el('select');for(const [value,label] of Object.entries(filterStyleLabels))style.append(new Option(label,value));style.value=plan?.style||'story';
    const project=el('select');
    const channelBox=el('div','st-post-channels');const boxes=[];
    const fillProjects=()=>{project.replaceChildren(new Option('Mọi truyện / dự án loại này',''));for(const item of state.planProjects?.[style.value]||[])project.append(new Option(`${item.project} (${item.videos} video)`,item.project));project.value=plan&&plan.style===style.value?plan.project:'';};
    const fillChannels=()=>{channelBox.replaceChildren();boxes.length=0;const defaults=Object.values(state.channelDefaults[style.value]||{});
      for(const channel of state.channels.filter(c=>c.connected===true&&String(c.id).includes(':'))){const input=el('input');input.type='checkbox';input.checked=plan&&plan.style===style.value?plan.channels.includes(channel.id):defaults.includes(channel.id);
        channelBox.append(append(el('label','st-post-channel'),input,append(el('span'),el('strong','',(channel.name||channel.id)),el('small','',channel.platform==='facebook'?'Facebook Reels · bản dọc':'YouTube · bản ngang 16:9'))));boxes.push({input,channel});}};
    style.onchange=()=>{fillProjects();fillChannels();};fillProjects();fillChannels();
    const times=el('input');times.value=(plan?.times||['19:00']).join(', ');times.placeholder='19:00, 21:30';
    const dayBox=el('div','st-plan-days');const dayInputs=DAY_NAMES.map((label,index)=>{const input=el('input');input.type='checkbox';input.checked=plan?plan.days.includes(index):true;dayBox.append(append(el('label'),input,el('span','',label)));return input;});
    const ai=el('input');ai.type='checkbox';ai.checked=plan?plan.ai_label:true;const on=el('input');on.type='checkbox';on.checked=plan?plan.enabled:true;
    const withShort=el('input');withShort.type='checkbox';withShort.checked=!!plan?.shorts;
    const save=el('button','','Lưu kế hoạch');save.type='submit';
    append(form,field('Tên kế hoạch',name),field('Loại video',style),field('Truyện / dự án',project),append(el('div','st-post-field'),el('span','','Đăng lên'),channelBox),
      field('Giờ đăng mỗi ngày (giờ Việt Nam, cách nhau bằng dấu phẩy)',times),append(el('div','st-post-field'),el('span','','Ngày trong tuần'),dayBox),
      append(el('label','st-post-channel'),ai,append(el('span'),el('strong','','Gắn nhãn nội dung AI'),el('small','','YouTube: "Nội dung bị thay đổi hoặc tổng hợp"'))),
      append(el('label','st-post-channel'),withShort,append(el('span'),el('strong','','Kèm bản ngắn 45–88 giây'),el('small','','3 giờ sau mỗi video: Reels trên Facebook, Shorts trên YouTube, dẫn về bản đầy đủ'))),
      append(el('label','st-post-channel'),on,append(el('span'),el('strong','','Bật kế hoạch'),el('small','','Tắt thì tool không xếp lịch mới; lịch đã xếp vẫn giữ'))),
      el('p','notice','Tool tự duyệt bản mới nhất của mỗi video khi xếp lịch. Video chỉ có lời đọc (MP3) và video chưa kiểm tra xong không được đăng.'),error,save);
    modal.box.append(form);
    form.onsubmit=async event=>{event.preventDefault();error.textContent='';save.disabled=true;
      const body={name:name.value.trim(),style:style.value,project:project.value,channels:boxes.filter(b=>b.input.checked).map(b=>b.channel.id),
        times:times.value.split(/[,\s]+/).filter(Boolean),days:dayInputs.map((input,index)=>input.checked?index:-1).filter(i=>i>=0),ai_label:ai.checked,enabled:on.checked,shorts:withShort.checked};
      try{await request('/api/publishing/plans'+(plan?'/'+plan.id:''),{method:plan?'PUT':'POST',body:JSON.stringify(body)});modal.close();toast('Đã lưu kế hoạch. Tool xếp lịch trong vài phút, hoặc bấm Xếp lịch ngay.');loadPlans();}
      catch(e){error.textContent=e.message;}finally{save.disabled=false;}};
  }
  function scheduleDetail(item) {const modal=dialog(item.title||item.video_title||'Chi tiết lịch đăng');append(modal.box,el('p','notice',prettyDate(item.publish_at)+' · Giờ Việt Nam'),stateBadge(item.state||item.status),el('p','',item.caption||'Chưa có lời đăng.'));if(item.message||item.error)modal.box.append(el('p','studio-error',item.message||item.error));if(item.remote_url){try{const url=new URL(item.remote_url);if(url.protocol==='https:'&&/^(www\.)?(youtube\.com|youtu\.be|facebook\.com)$/.test(url.hostname)){const link=el('a','button secondary','Mở bài đã đăng');link.href=url.href;link.target='_blank';link.rel='noopener';modal.box.append(link);}}catch{}}if(item.platform==='youtube'&&/^[\w-]{6,20}$/.test(item.remote_id||'')&&['scheduled_remote','processing','needs_attention'].includes(item.state)){
        // The tool may only upload to YouTube, not delete: the owner deletes the scheduled video in Studio, the tool then sees it gone.
        modal.box.append(el('p','notice','Muốn bỏ lịch này: xóa video trong YouTube Studio. Tool thấy video không còn ở 2 lần kiểm tra cách nhau 10 phút thì gỡ lịch, và Đăng tự động xếp lại tập này bằng bản dựng mới nhất.'));
        const studio=el('a','button secondary','Mở trong YouTube Studio');studio.href='https://studio.youtube.com/video/'+item.remote_id+'/edit';studio.target='_blank';studio.rel='noopener';
        const check=button('Kiểm tra lại',async()=>{check.disabled=true;try{const result=await request('/api/publishing/schedules/'+encodeURIComponent(item.id)+'/reconcile',{method:'POST',body:'{}'});modal.close();loadCalendar();toast(result.state==='cancelled'?'Video đã xóa trên YouTube: đã gỡ lịch.':result.phase==='missing'?result.error:'Video vẫn còn trên YouTube.');}catch(error){toast(error.message);check.disabled=false;}});
        append(modal.box,append(el('div','studio-dialog-actions'),studio,check));}
      // Đăng ngay: a YouTube video already on the channel goes public now; a Facebook post not sent yet is sent now.
      if((item.platform==='youtube'&&item.remote_id&&['scheduled_remote','processing','needs_attention'].includes(item.state))||(item.platform==='facebook'&&!item.remote_id&&['scheduled','blocked'].includes(item.state))){
        const now=button('Đăng ngay',async()=>{if(!global.confirm('Đăng "'+(item.title||'video')+'" công khai ngay bây giờ, không chờ tới giờ hẹn?'))return;now.disabled=true;
          try{const result=await request('/api/publishing/schedules/'+encodeURIComponent(item.id)+'/publish-now',{method:'POST',body:'{}'});modal.close();loadCalendar();toast(result.state==='published'?'Đã đăng công khai.':'Đang gửi bài lên kênh.');}
          catch(error){now.disabled=false;
            if(!/kết nối lại kênh YouTube/.test(error.message)){toast(error.message);return;}
            // The channel was connected before the "manage" permission: reconnect right here, then press Đăng ngay again.
            if(modal.box.querySelector('.studio-reconnect'))return;
            const box=el('div','studio-reconnect notice');const go=button('Kết nối lại YouTube',async()=>{go.disabled=true;try{const result=await request('/api/publishing/youtube/connect',{method:'POST',body:'{}'});const url=new URL(result.url);if(url.protocol!=='https:'||url.hostname!=='accounts.google.com')throw Error('Không nhận được địa chỉ đăng nhập Google hợp lệ.');global.open(url.href,'_blank','noopener');box.firstChild.textContent='Chọn đúng tài khoản của kênh này trên Google, bấm Cho phép, rồi quay lại bấm Đăng ngay.';}catch(e){toast(e.message);}finally{go.disabled=false;}});
            append(box,el('p','','Kênh này được kết nối trước khi tool có quyền đăng ngay. Kết nối lại một lần (đồng ý quyền "Quản lý tài khoản YouTube"):'),go);modal.box.append(box);}});
        modal.box.append(now);}
      if(['blocked','needs_attention'].includes(item.state))modal.box.append(button('Thử lại',async()=>{try{await request('/api/publishing/schedules/'+encodeURIComponent(item.id)+'/retry',{method:'POST',body:'{}'});modal.close();loadCalendar();}catch(error){toast(error.message);}}));if(['scheduled','blocked'].includes(item.state))modal.box.append(button('Hủy lịch đăng',async()=>{try{await request('/api/publishing/schedules/'+encodeURIComponent(item.id),{method:'DELETE'});modal.close();loadCalendar();toast('Đã hủy lịch đăng.');}catch(error){toast(error.message);}}));}
  labels.connected='Đã kết nối';
  Object.assign(labels,{uploading:'Đang tải lên',processing:'Đang xử lý trên kênh',scheduled_remote:'Kênh đã nhận lịch',needs_attention:'Cần bạn kiểm tra'});
  global.ContentStudio.navigate=navigate;
  installShell();
})(globalThis);
