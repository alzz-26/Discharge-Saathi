// Discharge Saathi - voice-first flow.
// Stages: language -> document -> confirm -> teachback -> daily.

const $ = id => document.getElementById(id);
const S = { session: null, lang: 'en', stage: 'language', listening: false, busy: false,
            teachIndex: 0, teachKey: null, dictating: false, dictation: [], teachTries: 0, awaitingCheckin: false, config: {} };

const T = (hi, en) => (S.lang === 'en' ? en : hi);
const SLOT = { morning: ['सुबह', 'Morning'], afternoon: ['दोपहर', 'Afternoon'], night: ['रात', 'Night'] };
const YES = ['haan', 'han', 'ha ', 'हाँ', 'हां', 'हा', 'sahi', 'सही', 'yes', 'correct', 'theek', 'ठीक', 'confirm', 'ji'];
const NO = ['nahi', 'nahin', 'नहीं', 'नही', 'galat', 'गलत', 'no', 'wrong'];
const has = (t, words) => words.some(w => (' ' + t.toLowerCase() + ' ').includes(w));

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: opts.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }, ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

// ------------------------------------------------------------------ chat + speech
function bubble(role, text, cls = '') {
  const chat = $('chat');
  const div = document.createElement('div');
  div.className = `bubble ${role} ${cls}`;
  div.textContent = text;
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
  return div;
}

async function say(text, { cls = '', lang = null } = {}) {
  const b = bubble('bot', text, cls);
  b.classList.add('speaking');
  await Voice.speak(text, lang || S.lang);
  b.classList.remove('speaking');
}

function setMic(state) {
  const btn = $('micBtn');
  btn.classList.toggle('on', state === 'listening');
  btn.classList.toggle('wait', state === 'thinking');
  $('micLabel').textContent = state === 'listening' ? T('सुन रहा हूँ… (रोकने के लिए दबाएँ)', 'Listening… (tap to stop)')
    : state === 'thinking' ? T('समझ रहा हूँ…', 'Thinking…') : T('दबाकर बोलिए', 'Tap and speak');
}

async function listen() {
  if (S.listening) { Voice.stopListening(); return; }
  if (!Voice.canListen()) {
    $('interim').textContent = T('इस ब्राउज़र में माइक नहीं चल रहा। नीचे बॉक्स में Wispr Flow से बोलकर लिखें।',
      'Mic not available in this browser. Dictate into the box below with Wispr Flow.');
    return;
  }
  S.listening = true; setMic('listening'); $('interim').textContent = '';
  try {
    const text = await Voice.listen(S.lang, S.session?.id, {
      onInterim: t => { $('interim').textContent = t; },
      onLevel: lvl => { $('micBtn').style.setProperty('--lvl', Math.min(1, lvl * 12)); },
    });
    S.listening = false; setMic('idle'); $('interim').textContent = '';
    if (text) await handle(text);
    else $('interim').textContent = T('कुछ सुनाई नहीं दिया, फिर से दबाकर बोलिए।', 'I did not hear anything. Tap and speak again.');
  } catch (err) {
    S.listening = false; setMic('idle');
    $('interim').textContent = err.message;
  }
}

async function handle(text) {
  if (S.busy) return;
  S.busy = true; setMic('thinking');
  bubble('me', text);
  try { await route(text); }
  catch (err) { await say(T('माफ़ कीजिए, कुछ गड़बड़ हुई: ', 'Sorry, something went wrong: ') + err.message, { cls: 'err' }); }
  finally { S.busy = false; if (!S.listening) setMic('idle'); }
}

async function autoListen() {
  // After a question, start listening automatically so the patient can just answer.
  if (Voice.canListen() && !S.listening) setTimeout(listen, 250);
}

// ------------------------------------------------------------------ stage routing
async function ensureSession() {
  if (!S.session) S.session = await api('/api/session', { method: 'POST' });
}

async function route(text) {
  await ensureSession();
  const t = text.toLowerCase();
  switch (S.stage) {
    case 'language': return chooseLanguage(t);
    case 'document':
      if (S.dictating) return addDictation(text);
      if (has(t, ['sample', 'सैंपल', 'demo', 'डेमो', 'namuna', 'नमूना'])) return loadSample(sampleNumber(t));
      if (has(t, ['read', 'tell', 'speak', 'padh', 'पढ़', 'बोलकर', 'bolkar', 'bata', 'बता', 'sunao', 'सुन'])) return startDictation();
      return say(T('पर्चा अपलोड कीजिए, "पढ़कर सुनाऊँगा" बोलकर पर्चा पढ़िए, या डेमो के लिए "सैंपल" बोलिए।',
        'Upload the document, say "read it" to read the paper aloud, or say "sample" for the demo.'));
    case 'confirm':
      if (has(t, ['another', 'new document', 'different', 'try again', 'dusra', 'दूसरा', 'naya', 'नया', 'फिर से'])) return goToStage('document', true);
      if (has(t, NO)) return say(T('कोई बात नहीं। अगर बस एक दवा गलत है, तो उसका निशान हटाकर "हाँ, सही है" बोलिए। पूरा पर्चा फिर से देना है तो "दूसरा पर्चा" बोलिए या नीचे बटन दबाइए।',
        'No problem. If just one medicine is wrong, untick it and say "yes, correct". To start again with another document, say "another document" or tap the button below.'), { cls: 'warn' });
      if (has(t, YES)) return confirmRecord();
      return say(T('कृपया "हाँ, सही है" या "नहीं" बोलिए।', 'Please say "yes, correct" or "no".'));
    case 'teachback': return answerTeachback(text);
    default:
      if (S.awaitingCheckin) { S.awaitingCheckin = false; return sendCheckin(text); }
      return ask(text);
  }
}

const ORDER = ['language', 'document', 'confirm', 'teachback', 'daily'];

function setStage(stage) {
  S.stage = stage;
  const cur = ORDER.indexOf(stage === 'explain' ? 'teachback' : stage);
  S.reached = Math.max(S.reached || 0, cur);
  document.querySelectorAll('#stepper li').forEach(li => {
    const i = ORDER.indexOf(li.dataset.stage);
    li.classList.toggle('done', i <= S.reached && i !== cur);
    li.classList.toggle('current', i === cur);
    li.classList.toggle('locked', i > S.reached);
    li.title = i > S.reached ? T('पहले पिछले चरण पूरे कीजिए', 'Finish the earlier steps first') : T('इस चरण पर जाएँ', 'Go to this step');
  });
  renderActions();
}

// Completed steps are clickable, so the patient can go back: new paper, re-check medicines, redo the quiz.
async function goToStage(stage, fromVoice = false) {
  if ($('chat').hidden || S.listening || (S.busy && !fromVoice)) return;
  const i = ORDER.indexOf(stage);
  if (stage === S.stage) return;
  if (i > (S.reached || 0)) {
    $('interim').textContent = T('पहले पिछले चरण पूरे कीजिए।', 'Finish the earlier steps first.');
    return;
  }
  S.busy = true;
  try {
    S.dictating = false; S.awaitingCheckin = false;
    if (stage === 'language') {
      setStage('language');
      await say(T('किस भाषा में बात करना चाहेंगे — हिंदी या इंग्लिश?', 'Which language would you like: English or Hindi?'));
    } else if (stage === 'document') {
      setStage('document');
      await say(T('नया पर्चा दीजिए: फ़ोटो या PDF अपलोड कीजिए, "पढ़कर सुनाऊँगा" बोलिए, या "सैंपल" बोलिए।',
        'Give me a new discharge paper: upload a photo or PDF, say "read it", or say "sample".'));
    } else if (stage === 'confirm') {
      ['scheduleCard', 'followCard', 'careCard', 'familyCard'].forEach(id => { $(id).hidden = true; });
      setStage('confirm'); renderConfirm();
      await say(T('स्क्रीन पर दवाइयां फिर से जांचिए। सही हो तो "हाँ, सही है" बोलिए।', 'Check the medicines on the screen again. Say "yes, correct" when they are right.'));
    } else if (stage === 'teachback') {
      setStage('teachback'); S.teachIndex = 0;
      S.busy = false;
      return nextTeachback();
    } else {
      $('confirmCard').hidden = true;
      setStage('daily'); renderChips(); renderPanel();
      await say(T('आप कभी भी माइक दबाकर पूछ सकते हैं।', 'Tap the mic and ask me anything.'));
    }
  } finally { S.busy = false; }
  if (S.stage !== 'daily') autoListen();
}

async function start() {
  $('welcome').hidden = true; $('chat').hidden = false; $('micDock').hidden = false;
  const wake = setTimeout(() => { $('interim').textContent = T('सर्वर जाग रहा है, कृपया कुछ सेकंड रुकिए…', 'Waking up the server, please wait a few seconds…'); }, 2500);
  try { await ensureSession(); } finally { clearTimeout(wake); $('interim').textContent = ''; }
  setStage('language');
  await say("Hello! I'm Discharge Saathi. Which language would you like to talk in: English or Hindi?", { lang: 'en' });
  await say('नमस्ते! हिंदी में बात करने के लिए "हिंदी" बोलिए।', { lang: 'hi' });
  autoListen();
}

async function chooseLanguage(t) {
  const en = has(t, ['english', 'इंग्लिश', 'अंग्रेज़ी', 'अंग्रेजी', 'angrezi']);
  const hi = has(t, ['hindi', 'हिंदी', 'हिन्दी']);
  if (!en && !hi) return say('कृपया "हिंदी" या "English" बोलिए। Please say Hindi or English.');
  await setLang(en ? 'en' : 'hi');
  setStage('document'); renderChips();
  await say(T('बहुत अच्छा। अब डिस्चार्ज पर्चा दीजिए: फ़ोटो या PDF अपलोड कीजिए, या "पढ़कर सुनाऊँगा" बोलकर पर्चा पढ़कर सुनाइए। डेमो के लिए "सैंपल" बोलिए।',
    'Great. Now give me the discharge paper: upload a photo or PDF, or say "read it" and read it out to me. Say "sample" for the demo.'));
  autoListen();
}

// ------------------------------------------------------------------ documents
async function uploadFile(file) {
  if (!file) return;
  bubble('me', `📄 ${file.name}`);
  S.busy = true; setMic('thinking');
  await say(T('पर्चा पढ़ रहा हूँ…', 'Reading your document…'));
  try {
    S.session = await api(`/api/session/${S.session.id}/document`, { method: 'POST', body: (() => { const f = new FormData(); f.append('file', file); return f; })() });
    await afterExtract();
  } catch (err) { await sayExtractError(err); }
  finally { S.busy = false; setMic('idle'); }
}

// "Read it to me": a caregiver reads the paper aloud; Gemini/Claude turns the speech into the plan.
const DONE = ['done', 'finished', "that's all", 'that is all', 'bas', 'बस', 'ho gaya', 'हो गया', 'khatam', 'ख़त्म', 'खत्म'];

async function startDictation() {
  S.dictating = true; S.dictation = [];
  renderActions();
  await say(T('ठीक है, पर्चा पढ़कर सुनाइए। हर दवा का नाम, डोज़, कब लेनी है और कितने दिन। साथ में अगली विज़िट और खाने-पीने के निर्देश भी। जब पूरा हो जाए तो "बस" बोलिए।',
    'Okay, read the paper to me. For each medicine: name, dose, when to take it and for how many days. Then the next visit and any food instructions. Say "done" when you finish.'));
  autoListen();
}

async function addDictation(text) {
  const t = text.toLowerCase().trim();
  const isDone = has(t, DONE) && t.split(/\s+/).length <= 4;
  if (!isDone) {
    S.dictation.push(text);
    $('interim').textContent = T(`${S.dictation.length} हिस्से सुन लिए। आगे पढ़िए, या "बस" बोलिए।`,
      `Got ${S.dictation.length} part(s). Keep reading, or say "done".`);
    autoListen();
    return;
  }
  if (!S.dictation.length) return say(T('अभी तक कुछ नहीं सुना। पर्चा पढ़िए।', "I haven't heard any instructions yet. Please read the paper."));
  S.dictating = false;
  await say(T('समझ रहा हूँ…', 'Working it out…'));
  try {
    const r = await withAiWait(api(`/api/session/${S.session.id}/dictate`, { method: 'POST', body: JSON.stringify({ text: S.dictation.join('. ') }) }));
    aiNote(r.ai);
    S.session = r;
    await afterExtract();
  } catch (err) {
    const busy = /busy/i.test(err.message);
    if (busy) S.dictating = true; // keep what was read, so they can retry with "done" in a moment
    else S.dictation = [];
    renderActions();
    await say(busy ? T('अभी सभी AI मॉडल व्यस्त हैं। कृपया कुछ मिनट बाद "बस" फिर बोलिए — आपका पढ़ा हुआ सेव है। या पर्चे की फ़ोटो अपलोड कीजिए।',
      'All AI models are busy right now. Please say "done" again in a few minutes - what you read is saved. Or upload a photo of the paper.') : err.message, { cls: busy ? 'warn' : 'err' });
  }
}

async function loadSample(n = 1) {
  try {
    S.session = await api(`/api/session/${S.session.id}/sample?n=${n}`, { method: 'POST' });
    await afterExtract();
  } catch (err) { await sayExtractError(err); }
}

function sampleNumber(t) {
  if (has(t, [' 3', 'three', 'teen', 'तीन', 'photo', 'फ़ोटो', 'फोटो', 'pneumonia', 'irfan'])) return 3;
  if (has(t, [' 2', 'two', 'do ', 'दो', 'heart', 'दिल', 'cardiac', 'sunita'])) return 2;
  return 1;
}

// When a document gives no medicines, say so clearly and keep the patient on the Document step.
async function sayExtractError(err) {
  if (err.message === 'LAB_REPORT') {
    setStage('document');
    await say(T('यह एक लैब टेस्ट रिपोर्ट लगती है — इसमें जांच के नतीजे हैं, दवाइयां या डिस्चार्ज निर्देश नहीं। कृपया अस्पताल का डिस्चार्ज समरी या डॉक्टर का पर्चा दीजिए, या कोई सैंपल आज़माइए।',
      'This looks like a lab test report: it has test results, not medicines or discharge instructions. Please upload the hospital discharge summary or the doctor\'s prescription, or try one of the samples.'), { cls: 'warn' });
    return;
  }
  if (err.message === 'NO_MEDICINES') {
    setStage('document');
    await say(T('इस पर्चे में मुझे कोई दवा नहीं मिली। कृपया दवाइयों वाले हिस्से की साफ़ फ़ोटो लीजिए, कोई दूसरी फ़ाइल चुनिए, "पढ़कर सुनाऊँगा" बोलिए, या कोई सैंपल आज़माइए।',
      "I couldn't find any medicines in this document. Please try a clearer photo of the medicine list, another file, say \"read it\" to read it aloud, or try one of the samples."), { cls: 'warn' });
    return;
  }
  await say(err.message, { cls: 'err' });
}

async function afterExtract() {
  setStage('confirm');
  $('panel').hidden = false;
  renderConfirm();
  const meds = S.session.record.medicines;
  const unclear = meds.filter(m => m.flags.some(f => f.includes('unclear')));
  const clear = meds.length - unclear.length;
  let msg = T(`आपके डिस्चार्ज निर्देश मिल गए हैं। मुझे ${meds.length} दवाइयां मिलीं, जिनमें से ${clear} साफ़ लिखी हैं।`,
    `I found your discharge instructions: ${meds.length} medicines, ${clear} of them clearly written.`);
  for (const m of unclear) {
    msg += T(` ${m.name} का डोज़ या समय साफ़ नहीं है, इसलिए मैं इसे शेड्यूल में नहीं जोड़ूँगा — अस्पताल से पूछ लें।`,
      ` The dose or timing of ${m.name} is not clear, so I will not add it to your schedule. Please confirm it with the hospital.`);
  }
  msg += T(' स्क्रीन पर दवाइयां देखकर बताइए — क्या यह सही है? "हाँ, सही है" बोलिए।',
    ' Please check the medicines on the screen. Is this correct? Say "yes, correct".');
  await say(msg);
  autoListen();
}

async function confirmRecord() {
  const ids = [...document.querySelectorAll('.med-check:checked')].map(c => c.value);
  S.session = await api(`/api/session/${S.session.id}/confirm`, { method: 'POST', body: JSON.stringify({ medicine_ids: ids }) });
  $('confirmCard').hidden = true;
  renderPanel();
  const r = await api(`/api/session/${S.session.id}/explain`);
  S.session = r.state;
  setStage('teachback');
  await say(r.reply);
  S.teachIndex = 0;
  await nextTeachback();
}

// ------------------------------------------------------------------ teach-back
async function nextTeachback() {
  const q = await api(`/api/session/${S.session.id}/teachback/${S.teachIndex}`);
  if (q.done) {
    S.session = q.state;
    setStage('daily'); renderChips(); renderPanel();
    await say(T('शाबाश! आपका रिकवरी प्लान तैयार है। अब आप कभी भी माइक दबाकर पूछ सकते हैं — जैसे "आज मुझे कौन सी दवाइयां लेनी हैं?"',
      'Well done! Your recovery plan is ready. Tap the mic any time and ask, for example, "Which medicines do I take today?"'));
    return;
  }
  S.teachKey = q.key; S.teachTries = 0;
  await say(q.question);
  autoListen();
}

async function answerTeachback(text) {
  const r = await api(`/api/session/${S.session.id}/teachback`, { method: 'POST', body: JSON.stringify({ key: S.teachKey, text }) });
  S.session = r.state;
  await say(r.reply, { cls: r.ok ? 'good' : 'warn' });
  S.teachTries++;
  if (r.ok || S.teachTries >= 2) { S.teachIndex++; return nextTeachback(); }
  autoListen();
}

// ------------------------------------------------------------------ daily companion
// While the AI works, show (and keep updating) a status bubble, so a slow or overloaded model
// never looks like a frozen app. Timings follow the server's 8 s limit per model.
async function withAiWait(promise) {
  if (!S.config.ai_enabled) return promise;
  const b = bubble('bot', T('सोच रहा हूँ…', 'Thinking…'), 'wait');
  const t0 = Date.now();
  const steps = [
    [2500, T('AI से पूछ रहा हूँ…', 'Asking the AI model…')],
    [8500, T('यह AI मॉडल अभी व्यस्त है। दूसरा मॉडल आज़मा रहा हूँ, कृपया कुछ सेकंड रुकिए…',
      'This AI model is overloaded. Trying another model, please wait a few seconds…')],
    [17000, T('वह भी व्यस्त है। आख़िरी बैकअप मॉडल आज़मा रहा हूँ…', 'That one is busy too. Trying the last backup model…')],
    [25000, T('बस थोड़ा और इंतज़ार कीजिए…', 'Almost there, please wait a little longer…')],
  ];
  const timer = setInterval(() => {
    const el = Date.now() - t0;
    const step = steps.filter(([ms]) => el >= ms).pop();
    if (step) b.textContent = `${step[1]} (${Math.round(el / 1000)}s)`;
  }, 500);
  try { return await promise; }
  finally { clearInterval(timer); b.remove(); }
}

function aiNote(ai) {
  if (!ai) return;
  if (ai.status === 'fallback_ok' && ai.model) {
    $('interim').textContent = T(`पहला AI मॉडल व्यस्त था; जवाब ${ai.model} ने दिया।`, `The first AI model was busy, so ${ai.model} answered.`);
  }
}

async function ask(text) {
  const r = await withAiWait(api(`/api/session/${S.session.id}/ask`, { method: 'POST', body: JSON.stringify({ text }) }));
  S.session = r.state;
  renderPanel();
  if (r.safety?.level === 'urgent') showUrgent(r.safety);
  aiNote(r.ai);
  await say(r.reply, { cls: r.safety?.level === 'urgent' ? 'err' : r.intent === 'ai_busy' ? 'warn' : '' });
  if (r.ai?.status === 'all_busy' && r.intent !== 'ai_busy') {
    await say(T('अभी सभी AI मॉडल व्यस्त हैं, इसलिए यह जवाब आपके सेव किए गए प्लान से है। ज़्यादा विस्तार से जवाब के लिए कुछ मिनट बाद फिर पूछिए।',
      'All AI models are busy right now, so this answer comes from your saved plan. Ask again in a few minutes for a fuller answer.'), { cls: 'warn' });
  }
}

async function startCheckin() {
  S.awaitingCheckin = true;
  await say(T('आज आपकी तबियत कैसी है? कोई नई तकलीफ़ या लक्षण?', 'How are you feeling today? Any new problem or symptom?'));
  autoListen();
}

async function sendCheckin(text) {
  const r = await api(`/api/session/${S.session.id}/checkin`, { method: 'POST', body: JSON.stringify({ text }) });
  S.session = r.state;
  renderPanel();
  if (r.safety.level === 'urgent') showUrgent(r.safety);
  await say(r.reply, { cls: r.safety.level === 'urgent' ? 'err' : r.safety.level === 'watch' ? 'warn' : 'good' });
}

function showUrgent(safety) {
  const help = S.session.record.helpline || '';
  const box = $('urgent');
  box.hidden = false;
  box.innerHTML = `<strong>⚠ ${T('चेतावनी संकेत', 'Warning sign')}</strong>
    <p>${T('आपके पर्चे में लिखा है', 'Your document says')}: “${esc(safety.matched[0] || '')}”</p>
    <a class="callbtn" href="tel:${esc(help.replace(/[^\d+]/g, ''))}">📞 ${T('अस्पताल को कॉल करें', 'Call hospital')} ${esc(help)}</a>
    <a class="callbtn red" href="tel:108">🚑 108</a>
    <p class="small">${T('परिवार को सूचना भेजी गई (डेमो)', 'Family alerted (demo)')}</p>`;
}

// ------------------------------------------------------------------ rendering
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function renderActions() {
  const a = $('actions');
  a.innerHTML = '';
  if (S.stage === 'language') {
    a.hidden = false;
    a.append(btn('हिंदी', () => handle('हिंदी')), btn('English', () => handle('English')));
  } else if (S.stage === 'document') {
    a.hidden = false;
    if (S.dictating) {
      a.append(btn(T('✔ बस, पूरा हो गया', '✔ Done reading'), () => handle(T('बस', 'done')), 'primary'));
      return;
    }
    a.append(btn(T('📄 पर्चा अपलोड करें', '📄 Upload document'), () => $('fileInput').click(), 'primary'),
      btn(T('🎙 पढ़कर सुनाऊँ', '🎙 Read it to me'), () => handle(T('पढ़कर सुनाऊँगा', 'read it'))));
    // Three fictional demo documents of different kinds, each usable directly or downloadable.
    const samples = [
      [1, T('सैंपल 1 · सर्जरी (PDF)', 'Sample 1 · Surgery (PDF)'), '/api/sample/1.pdf'],
      [2, T('सैंपल 2 · हार्ट कार्ड (PDF)', 'Sample 2 · Heart card (PDF)'), '/api/sample/2.pdf'],
      [3, T('सैंपल 3 · फ़ोटो पर्चा (OCR)', 'Sample 3 · Photo prescription (OCR)'), '/api/sample/3.jpg'],
    ];
    const box = document.createElement('div');
    box.className = 'samples';
    box.innerHTML = `<span class="small">${T('डेमो सैंपल (काल्पनिक):', 'Demo samples (fictional):')}</span>`;
    for (const [n, label, file] of samples) {
      const row = document.createElement('span');
      row.className = 'sample-row';
      row.append(btn(label, () => handle(`${T('सैंपल', 'sample')} ${n}`)));
      const dl = document.createElement('a');
      dl.href = file; dl.target = '_blank'; dl.className = 'link'; dl.textContent = T('फ़ाइल', 'file');
      dl.title = T('डाउनलोड करके "पर्चा अपलोड करें" से आज़माइए', 'Download it and try it with "Upload document"');
      row.append(dl);
      box.append(row);
    }
    a.append(box);
  } else if (S.stage === 'confirm') {
    a.hidden = false;
    a.append(btn(T('✔ हाँ, सही है', '✔ Yes, correct'), () => handle(T('हाँ, सही है', 'yes, correct')), 'primary'),
      btn(T('✗ नहीं, दूसरा पर्चा दूँगा', '✗ No, try another document'), () => handle(T('दूसरा पर्चा', 'another document'))));
  } else if (S.stage === 'daily') {
    a.hidden = false;
    a.append(btn(T('🩺 आज की तबियत बताएं', '🩺 Daily check-in'), startCheckin, 'primary'),
      btn(T('🔁 पूरा प्लान फिर सुनें', '🔁 Hear my plan again'), async () => {
        const r = await api(`/api/session/${S.session.id}/explain`); await say(r.reply); setStage('daily');
      }));
  } else { a.hidden = true; }
}

function btn(label, fn, cls = '') {
  const b = document.createElement('button');
  b.textContent = label; b.className = cls; b.onclick = fn;
  return b;
}

function renderChips() {
  const chips = S.stage === 'daily' ? (S.lang === 'en'
    ? ['Which medicines do I take today?', 'When is my next hospital visit?', 'Can I go for a walk?', 'What should I avoid eating?', 'I took my morning medicines', 'I have a fever']
    : ['आज मुझे कौन सी दवाइयां लेनी हैं?', 'मेरा अगला हॉस्पिटल विज़िट कब है?', 'क्या मैं टहल सकता हूँ?', 'मुझे क्या नहीं खाना चाहिए?', 'मैंने सुबह की दवाई ले ली', 'मुझे बुखार आ रहा है'])
    : [];
  const box = $('chips');
  box.innerHTML = chips.length ? `<span class="chip-label">${T('ऐसे बोलकर पूछें', 'Try saying')}:</span>` : '';
  chips.forEach(c => { const b = btn(`“${c}”`, () => handle(c), 'chip'); box.append(b); });
}

function renderConfirm() {
  const r = S.session.record;
  const card = $('confirmCard');
  card.hidden = false;
  card.innerHTML = `<h2>${T('जांचें: पर्चे से निकाली जानकारी', 'Check: what I read from your document')}</h2>
    <p class="meta">${esc(r.patient.name)} · ${esc(r.patient.age)} ${T('वर्ष', 'yrs')} · ${esc(r.hospital)}<br>
    ${esc(r.procedure || r.diagnosis)}</p>
    <table class="meds"><thead><tr><th></th><th>${T('दवा', 'Medicine')}</th><th>${T('कब', 'When')}</th><th>${T('कितने दिन', 'Days')}</th></tr></thead><tbody>
    ${r.medicines.map(m => {
      const blocked = m.flags.some(f => f.includes('unclear'));
      return `<tr class="${blocked ? 'flag' : ''}">
        <td><input type="checkbox" class="med-check" value="${m.id}" ${blocked ? 'disabled' : 'checked'}></td>
        <td><strong>${esc(m.name)} ${esc(m.strength)}</strong><br><small>${esc(m.dose)} ${m.food ? '· ' + (m.food === 'before' ? T('खाने से पहले', 'before food') : T('खाने के बाद', 'after food')) : ''} ${m.prn ? '· ' + T('ज़रूरत पर', 'only if needed') : ''}</small>
        ${m.flags.length ? `<div class="flags">⚠ ${m.flags.map(esc).join(', ')}${blocked ? ' — ' + T('अस्पताल से पूछें', 'confirm with hospital') : ''}</div>` : ''}</td>
        <td>${m.slots.map(s => SLOT[s][S.lang === 'en' ? 1 : 0]).join(', ') || '—'}</td>
        <td>${m.duration_days ?? '—'}</td></tr>`;
    }).join('')}</tbody></table>
    <p class="meta">${T('तरीका', 'Read using')}: ${esc(r.text_method)} → ${esc(r.extraction_method)}. ${T('पुष्टि के बिना कोई दवा शेड्यूल में नहीं जाती।', 'No medicine enters the schedule until you confirm it.')}</p>`;
}

function renderPanel() {
  const st = S.session, r = st.record;
  if (!r || S.stage === 'confirm') return;
  $('panel').hidden = false;
  const active = r.medicines.filter(m => m.verified && m.slots.length);
  const pending = r.medicines.filter(m => !m.verified || !m.slots.length);

  $('scheduleCard').hidden = false;
  $('scheduleCard').innerHTML = `<h2>💊 ${T('आज का दवा शेड्यूल', "Today's medicine schedule")}</h2>` +
    ['morning', 'afternoon', 'night'].map(s => {
      const ms = active.filter(m => m.slots.includes(s));
      if (!ms.length) return '';
      return `<div class="slot"><h3>${SLOT[s][S.lang === 'en' ? 1 : 0]}</h3>${ms.map(m => {
        const done = st.taken[`${m.id}:${s}`];
        return `<div class="dose ${done ? 'taken' : ''}"><span>${done ? '✅' : '⬜'}</span>
          <div><strong>${esc(m.name)} ${esc(m.strength)}</strong> · ${esc(m.dose)}
          <small>${m.food ? (m.food === 'before' ? T('खाने से पहले', 'before food') : T('खाने के बाद', 'after food')) : ''}${m.prn ? ' · ' + T('सिर्फ़ दर्द/बुखार पर', 'only if pain/fever') : ''}</small></div></div>`;
      }).join('')}</div>`;
    }).join('') +
    (pending.length ? `<div class="pending">⚠ ${T('अस्पताल से पुष्टि बाकी', 'Awaiting hospital confirmation')}: ${pending.map(m => esc(m.name)).join(', ')}</div>` : '');

  const f = r.followup;
  $('followCard').hidden = !f.date;
  $('followCard').innerHTML = `<h2>📅 ${T('अगली अस्पताल विज़िट', 'Next hospital visit')}</h2>
    <p class="big-date">${esc(fmtDate(f.date))} · ${esc(f.time)}</p><p>${esc(f.place)}</p>
    ${f.bring ? `<p class="small">${T('साथ ले जाएं', 'Bring')}: ${esc(f.bring)}</p>` : ''}`;

  $('careCard').hidden = false;
  $('careCard').innerHTML = `<h2>📋 ${T('देखभाल के निर्देश', 'Care instructions')}</h2>
    ${section(T('खाना', 'Food'), r.diet)}${section(T('घाव', 'Wound'), r.wound_care)}${section(T('चलना-फिरना', 'Activity'), r.activity)}
    ${section(T('⚠ इन लक्षणों पर तुरंत अस्पताल', '⚠ Go to hospital immediately if'), r.warning_signs.map(w => w.text), 'warnlist')}`;

  $('familyCard').hidden = false;
  $('familyCard').innerHTML = `<h2>👪 ${T('परिवार के लिए (सहमति से)', 'Family view (with consent)')}</h2>
    <p class="small">${T('दवा ली गई', 'Doses taken')}: ${Object.keys(st.taken).length} · ${T('टीच-बैक', 'Teach-back')}: ${Object.values(st.teachback).flat().filter(Boolean).length}/${Object.values(st.teachback).flat().length || 0} ${T('सही', 'correct')}</p>
    ${st.checkins.length ? `<ul class="log">${st.checkins.slice(-5).reverse().map(c => `<li class="${c.level}"><b>${esc(c.at.slice(11))}</b> “${esc(c.said)}” → ${esc(c.level)}</li>`).join('')}</ul>` : `<p class="small">${T('अभी कोई चेक-इन नहीं', 'No check-ins yet')}</p>`}
    ${st.alerts.length ? `<p class="alert-line">🔔 ${st.alerts.length} ${T('अलर्ट भेजा गया', 'alert(s) sent')}</p>` : ''}`;
}

function section(title, items, cls = '') {
  if (!items?.length) return '';
  return `<h3>${title}</h3><ul class="${cls}">${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>`;
}

function fmtDate(iso) {
  if (!iso) return '';
  return new Date(iso + 'T00:00:00').toLocaleDateString(S.lang === 'en' ? 'en-IN' : 'hi-IN', { weekday: 'long', day: 'numeric', month: 'long' });
}

// ------------------------------------------------------------------ language
async function setLang(lang) {
  S.lang = lang;
  if (!$('chat').hidden) await ensureSession();
  if (S.session) {
    S.session = await api(`/api/session/${S.session.id}/language`, { method: 'POST', body: JSON.stringify({ lang }) });
    // Switching language later keeps the current step.
    if (S.stage !== 'language') { await api(`/api/session/${S.session.id}`); }
  }
  applyLangUI();
  renderChips();
  if (S.session?.record && S.stage !== 'confirm') renderPanel();
  if (S.stage === 'confirm') renderConfirm();
}

function applyLangUI() {
  document.documentElement.lang = S.lang;
  $('langEn').classList.toggle('on', S.lang === 'en');
  $('langHi').classList.toggle('on', S.lang === 'hi');
  document.querySelectorAll('#stepper li').forEach(li => { li.firstChild.textContent = S.lang === 'en' ? li.dataset.en : li.dataset.hi; });
  $('welcomeTitle').innerHTML = T('आपके अस्पताल के निर्देश,<br>आपकी अपनी भाषा में।', 'Your hospital instructions,<br>explained by voice.');
  $('welcomeSub').textContent = T('Your hospital instructions, in your own language.', 'आपके अस्पताल के निर्देश, आपकी अपनी भाषा में।');
  $('welcomeHint').textContent = T('बस बोलिए। पढ़ने या टाइप करने की ज़रूरत नहीं। Chrome में सबसे अच्छा चलता है।', 'Just speak. No reading or typing needed. Best in Chrome.');
  $('startBtn').textContent = T('🎙 शुरू करें', '🎙 Start');
  $('typeInput').placeholder = T('या यहाँ Wispr Flow से बोलकर लिखें', 'Or dictate here with Wispr Flow');
  $('sendBtn').textContent = T('भेजें', 'Send');
  if (!S.listening) setMic('idle');
  renderActions();
}

// ------------------------------------------------------------------ boot
async function boot() {
  // Wire the buttons first: on a sleeping server /api/config can take a while to answer.
  $('startBtn').onclick = start;
  document.querySelectorAll('#stepper li').forEach(li => {
    li.tabIndex = 0; li.setAttribute('role', 'button');
    li.onclick = () => goToStage(li.dataset.stage);
    li.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); goToStage(li.dataset.stage); } };
  });
  setStage('language');
  $('langEn').onclick = () => setLang('en');
  $('langHi').onclick = () => setLang('hi');
  $('micBtn').onclick = listen;
  $('fileInput').onchange = e => uploadFile(e.target.files[0]);
  $('typeForm').onsubmit = e => {
    e.preventDefault();
    const v = $('typeInput').value.trim();
    if (v) { $('typeInput').value = ''; handle(v); }
  };
  applyLangUI();
  setMic('idle');
  try {
    S.config = await api('/api/config');
    Voice.setConfig(S.config);
    $('voiceBadge').textContent = '🎙 ' + (S.config.wispr_enabled ? 'Wispr Flow API' : 'Browser voice · Wispr key not set');
    $('voiceBadge').classList.toggle('on', S.config.wispr_enabled);
    $('aiBadge').textContent = S.config.ai_enabled ? '✦ AI: ' + S.config.ai_provider : '✦ Rules engine · AI key not set';
  } catch (e) { console.error(e); }
}
boot();
