// Voice layer for Discharge Saathi.
// Input:  Wispr Flow API (16 kHz WAV recorded here, sent through our server) when a key is set,
//         otherwise the browser's built-in speech recognition.
// Output: browser speech synthesis in Hindi or English.

const Voice = (() => {
  let config = { wispr_enabled: false };
  let voices = [];

  function loadVoices() { voices = window.speechSynthesis ? speechSynthesis.getVoices() : []; }
  if (window.speechSynthesis) {
    loadVoices();
    speechSynthesis.onvoiceschanged = loadVoices;
  }

  function pickVoice(lang) {
    const want = lang === 'en' ? ['en-IN', 'en-GB', 'en-US', 'en'] : ['hi-IN', 'hi'];
    for (const code of want) {
      const v = voices.find(v => v.lang && v.lang.toLowerCase().startsWith(code.toLowerCase()));
      if (v) return v;
    }
    return null;
  }

  // Speak text sentence by sentence (long utterances get cut off in some browsers).
  function speak(text, lang, onSentence) {
    return new Promise(resolve => {
      if (!window.speechSynthesis || !text) return resolve();
      speechSynthesis.cancel();
      const clean = text.replace(/[✓•]/g, '').replace(/\s+/g, ' ');
      const parts = clean.match(/[^।.!?]+[।.!?]?/g) || [clean];
      const voice = pickVoice(lang);
      let i = 0;
      const next = () => {
        if (i >= parts.length) return resolve();
        const u = new SpeechSynthesisUtterance(parts[i].trim());
        u.lang = lang === 'en' ? 'en-IN' : 'hi-IN';
        if (voice) u.voice = voice;
        u.rate = 0.92;
        u.onend = () => { i++; next(); };
        u.onerror = () => { i++; next(); };
        if (onSentence) onSentence(i);
        speechSynthesis.speak(u);
      };
      next();
    });
  }

  function stopSpeaking() { if (window.speechSynthesis) speechSynthesis.cancel(); }

  // ------------------------------------------------------------ Wispr Flow path
  function encodeWav(samples, rate) {
    const buf = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)); };
    str(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); str(8, 'WAVE');
    str(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
    view.setUint16(34, 16, true); str(36, 'data'); view.setUint32(40, samples.length * 2, true);
    let o = 44;
    for (const s of samples) {
      const c = Math.max(-1, Math.min(1, s));
      view.setInt16(o, c < 0 ? c * 0x8000 : c * 0x7fff, true); o += 2;
    }
    return buf;
  }

  function downsample(data, from, to) {
    if (from === to) return data;
    const ratio = from / to, out = new Float32Array(Math.floor(data.length / ratio));
    for (let i = 0; i < out.length; i++) {
      const start = Math.floor(i * ratio), end = Math.floor((i + 1) * ratio);
      let sum = 0;
      for (let j = start; j < end && j < data.length; j++) sum += data[j];
      out[i] = sum / Math.max(1, end - start);
    }
    return out;
  }

  function toBase64(buf) {
    const bytes = new Uint8Array(buf);
    let bin = '';
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }

  let activeStop = null;

  // Record until ~1.4 s of silence after speech, a 12 s cap, or stop() is called.
  async function recordWav(onLevel) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = ctx.createMediaStreamSource(stream);
    const proc = ctx.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    let heard = false, silentFor = 0;
    const started = performance.now();
    return new Promise(resolve => {
      const finish = () => {
        proc.disconnect(); src.disconnect(); stream.getTracks().forEach(t => t.stop());
        const total = chunks.reduce((n, c) => n + c.length, 0);
        const all = new Float32Array(total);
        let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
        const rate = ctx.sampleRate;
        ctx.close();
        activeStop = null;
        resolve({ wav: encodeWav(downsample(all, rate, 16000), 16000), heard });
      };
      activeStop = finish;
      proc.onaudioprocess = e => {
        const d = new Float32Array(e.inputBuffer.getChannelData(0));
        chunks.push(d);
        let sum = 0; for (const s of d) sum += s * s;
        const rms = Math.sqrt(sum / d.length);
        if (onLevel) onLevel(rms);
        if (rms > 0.02) { heard = true; silentFor = 0; } else if (heard) silentFor += d.length / ctx.sampleRate;
        const elapsed = (performance.now() - started) / 1000;
        if ((heard && silentFor > 1.4) || elapsed > 12 || (!heard && elapsed > 7)) finish();
      };
      src.connect(proc); proc.connect(ctx.destination);
    });
  }

  async function listenWispr(lang, sessionId, onLevel) {
    const { wav, heard } = await recordWav(onLevel);
    if (!heard) return '';
    const res = await fetch('/api/transcribe', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ audio_b64: toBase64(wav), lang, session_id: sessionId }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Wispr Flow transcription failed');
    return (await res.json()).text || '';
  }

  // ------------------------------------------------------------ Browser fallback
  function browserSupported() { return !!(window.SpeechRecognition || window.webkitSpeechRecognition); }

  function listenBrowser(lang, onInterim) {
    return new Promise((resolve, reject) => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) return reject(new Error('This browser has no speech recognition. Use Chrome, or dictate with Wispr Flow into the text box.'));
      const r = new SR();
      r.lang = lang === 'en' ? 'en-IN' : 'hi-IN';
      r.interimResults = true;
      r.maxAlternatives = 1;
      let final = '';
      r.onresult = e => {
        let interim = '';
        for (let i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) final += e.results[i][0].transcript;
          else interim += e.results[i][0].transcript;
        }
        if (onInterim) onInterim(final + interim);
      };
      r.onerror = e => { activeStop = null; e.error === 'no-speech' ? resolve('') : reject(new Error('Mic error: ' + e.error)); };
      r.onend = () => { activeStop = null; resolve(final.trim()); };
      activeStop = () => r.stop();
      r.start();
    });
  }

  return {
    setConfig(c) { config = c; },
    usingWispr() { return !!config.wispr_enabled; },
    canListen() { return config.wispr_enabled ? !!navigator.mediaDevices : browserSupported(); },
    speak, stopSpeaking,
    stopListening() { if (activeStop) activeStop(); },
    async listen(lang, sessionId, { onInterim, onLevel } = {}) {
      stopSpeaking();
      if (config.wispr_enabled) {
        try { return await listenWispr(lang, sessionId, onLevel); }
        catch (err) {
          if (!browserSupported()) throw err;
          console.warn('Wispr Flow failed, using browser speech:', err);
        }
      }
      return listenBrowser(lang, onInterim);
    },
  };
})();
