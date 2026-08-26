import { XiaojingPuppet } from "./puppet/xiaojing.js";

const USER_ID = "live2d_user";
const SESSION_STORAGE_KEY = "aimemory:live2d-session";
const ADMIN_NAVIGATION_KEY = "aimemory:navigating-to-admin";
const ADMIN_NAVIGATION_WINDOW_MS = 5000;
const CURRENT_TRANSCRIPT_MAX_ITEMS = 24;
const CURRENT_TRANSCRIPT_MAX_CHARS = 12000;
const MODEL_URL = "/web/models/xiaojing/xiaojing.model.json";

const messagesEl = document.querySelector("#messages");
const formEl = document.querySelector("#chat-form");
const inputEl = document.querySelector("#message-input");
const sendMessageEl = document.querySelector("#send-message");
const stopGenerationEl = document.querySelector("#stop-generation");
const voiceToggleEl = document.querySelector("#voice-toggle");
const stopSpeechEl = document.querySelector("#stop-speech");
const voiceStatusEl = document.querySelector("#voice-status");
const apiStatusEl = document.querySelector("#api-status");
const authFormEl = document.querySelector("#auth-form");
const authTokenInputEl = document.querySelector("#auth-token-input");
const authStatusEl = document.querySelector("#auth-status");
const relationshipLabelEl = document.querySelector("#relationship-label");
const relationshipDetailEl = document.querySelector("#relationship-detail");
const relationshipProgressEl = document.querySelector("#relationship-progress");
const modelStatusEl = document.querySelector("#model-status");
const modelAutoEl = document.querySelector("#model-auto");
const modelGazeEl = document.querySelector("#model-gaze");
const modelMeshEl = document.querySelector("#model-mesh");
const modelMicrophoneEl = document.querySelector("#model-microphone");
const modelSpeechTestEl = document.querySelector("#model-speech-test");
const modelResetEl = document.querySelector("#model-reset");
const apiKeyFormEl = document.querySelector("#api-key-form");
const apiKeyInputEl = document.querySelector("#api-key-input");
const modelInputEl = document.querySelector("#model-input");
const baseUrlInputEl = document.querySelector("#base-url-input");
const exitSessionEl = document.querySelector("#exit-session");
const adminEntryEl = document.querySelector(".admin-entry");

let live2dModel = null;
let sessionEnded = false;
let appStarted = false;
let activeChatController = null;
let retryableTurn = null;
let voiceEnabled = loadVoicePreference();
let sessionState = loadSessionState();
let transcript = sessionState.transcript;
const SESSION_ID = sessionState.sessionId;

function setAuthenticationRequired(message = "请输入本地访问令牌") {
  if (activeChatController) activeChatController.abort();
  if (typeof speechPlayer !== "undefined") speechPlayer.stop();
  authFormEl.hidden = false;
  authStatusEl.textContent = message;
  apiKeyFormEl.hidden = true;
  inputEl.disabled = true;
  sendMessageEl.hidden = false;
  sendMessageEl.disabled = true;
  stopGenerationEl.hidden = true;
  exitSessionEl.disabled = true;
}

function setAuthenticated() {
  authFormEl.hidden = true;
  setChatBusy(Boolean(activeChatController));
}

function setChatBusy(busy) {
  const canChat = authFormEl.hidden && !sessionEnded;
  inputEl.disabled = busy || !canChat;
  sendMessageEl.hidden = busy;
  sendMessageEl.disabled = busy || !canChat;
  stopGenerationEl.hidden = !busy;
  stopGenerationEl.disabled = !busy;
  exitSessionEl.disabled = busy || !canChat;
}

async function apiFetch(url, options) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    setAuthenticationRequired("验证已失效，请重新输入令牌");
    throw new Error("需要本地访问验证");
  }
  return response;
}

function createSessionState() {
  return {
    sessionId: `live2d_${Date.now()}`,
    transcript: [],
  };
}

function loadSessionState() {
  try {
    const raw = sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return createSessionState();
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed.sessionId !== "string" || !Array.isArray(parsed.transcript)) {
      return createSessionState();
    }
    return {
      sessionId: parsed.sessionId,
      transcript: parsed.transcript.filter(
        (item) =>
          item &&
          typeof item.role === "string" &&
          typeof item.content === "string",
      ),
    };
  } catch (error) {
    return createSessionState();
  }
}

function persistSessionState() {
  try {
    sessionStorage.setItem(
      SESSION_STORAGE_KEY,
      JSON.stringify({
        sessionId: SESSION_ID,
        transcript,
      }),
    );
  } catch (error) {
    // Session restore is best-effort; chatting should keep working if storage is unavailable.
  }
}

function clearSessionState() {
  try {
    sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch (error) {
    // Ignore storage failures during shutdown.
  }
}

function shouldSkipSilentEndForAdminNavigation() {
  try {
    const raw = sessionStorage.getItem(ADMIN_NAVIGATION_KEY);
    if (!raw) return false;
    const startedAt = Number(raw);
    if (!Number.isFinite(startedAt)) return false;
    return Date.now() - startedAt < ADMIN_NAVIGATION_WINDOW_MS;
  } catch (error) {
    return false;
  }
}

function restoreTranscript() {
  messagesEl.innerHTML = "";
  transcript.forEach((entry, index) => {
    const item = document.createElement("div");
    item.className = `message ${entry.role}`;
    item.textContent = entry.content;
    item.dataset.transcriptIndex = String(index);
    messagesEl.appendChild(item);
  });
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function openingGreeting(date = new Date()) {
  const hour = date.getHours();
  if (hour >= 5 && hour < 11) return "早上好呀。";
  if (hour >= 11 && hour < 14) return "中午好。";
  if (hour >= 14 && hour < 18) return "下午好呀。";
  if (hour >= 18 && hour < 23) return "晚上好。";
  return "还没睡啊。";
}

window.openingGreeting = openingGreeting;

async function appendOpeningGreeting() {
  try {
    const response = await apiFetch("/v1/opening-greeting");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    appendMessage("assistant", data.greeting || openingGreeting());
  } catch (error) {
    appendMessage("assistant", openingGreeting());
  }
}

function appendMessage(role, text, { persist = true } = {}) {
  const item = document.createElement("div");
  item.className = `message ${role}`;
  item.textContent = text;
  if (persist) {
    item.dataset.transcriptIndex = String(transcript.length);
    transcript.push({
      role,
      content: text,
      created_at: new Date().toISOString(),
    });
  }
  messagesEl.appendChild(item);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  if (persist) persistSessionState();
  return item;
}

function updateMessage(item, role, text) {
  item.className = `message ${role}`;
  item.textContent = text;
  const index = Number(item.dataset.transcriptIndex);
  if (Number.isInteger(index) && transcript[index]) {
    transcript[index] = {
      ...transcript[index],
      role,
      content: text,
      updated_at: new Date().toISOString(),
    };
    persistSessionState();
  }
}

function previewStreamingMessage(item, text) {
  item.className = "message assistant";
  item.textContent = text;
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function createTurnId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return `turn_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

function commitExchange(userItem, assistantItem, message, reply, turnId) {
  const createdAt = new Date().toISOString();
  const userIndex = transcript.length;
  transcript.push({ role: "user", content: message, created_at: createdAt, turn_id: turnId });
  const assistantIndex = transcript.length;
  transcript.push({ role: "assistant", content: reply, created_at: createdAt, turn_id: turnId });
  userItem.dataset.transcriptIndex = String(userIndex);
  assistantItem.dataset.transcriptIndex = String(assistantIndex);
  persistSessionState();
}

async function checkApi() {
  try {
    const response = await apiFetch("/v1/status");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const llm = data.llm;
    const keyText = llm.key_detected ? `Key: ${llm.key_source || "未知"}` : "Key: 未配置";
    const resultText =
      llm.last_success === true
        ? "API调用成功"
        : llm.last_success === false
          ? `API调用失败：${llm.last_error || "未知错误"}`
          : "API待验证";
    apiStatusEl.textContent = `${keyText} | 模型: ${llm.model} | ${resultText}`;
    const speech = data.speech || {};
    speechPlayer.configure({
      available: Boolean(speech.enabled && speech.configured),
      enabled: voiceEnabled,
      sampleRate: speech.sample_rate,
      chunking: speech.chunking,
    });
    modelInputEl.value = llm.model || "gpt-5.5";
    baseUrlInputEl.value = llm.base_url || "https://api.sailapi.top/v1";
    apiKeyFormEl.hidden = Boolean(llm.key_detected);
  } catch (error) {
    apiStatusEl.textContent = `后端服务不可用：${error.message}`;
    apiKeyFormEl.hidden = false;
    speechPlayer.configure({ available: false, enabled: false, sampleRate: 32000 });
  }
}

async function refreshRelationshipState() {
  try {
    const response = await apiFetch(`/v1/relationship-state/${USER_ID}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    relationshipLabelEl.textContent = data.label || "熟人安全";
    relationshipDetailEl.textContent = `阶段 ${data.stage || "new"} · ${Number(data.affinity) || 0}/${Number(data.trust) || 0}/${Number(data.stability) || 0}`;
    const progress = Math.max(0, Math.min(100, Number(data.affinity) || 0));
    relationshipProgressEl.style.width = `${progress}%`;
  } catch (error) {
    relationshipLabelEl.textContent = "熟人安全";
    relationshipDetailEl.textContent = "阶段 new · 20/20/20";
    relationshipProgressEl.style.width = "20%";
  }
}

async function saveApiKey(apiKey, model, baseUrl) {
  const response = await apiFetch("/v1/config/api-key", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: apiKey, model, base_url: baseUrl }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function initLive2D() {
  const canvas = document.querySelector("#live2d-canvas");
  try {
    live2dModel = await XiaojingPuppet.create(canvas, MODEL_URL);
    document.querySelector("#xiaojing-portrait").hidden = true;
    canvas.dataset.puppetReady = "true";
    modelStatusEl.dataset.live2d = "小景可动模型已加载";
    modelStatusEl.textContent = modelStatusEl.dataset.live2d;
    setModelControlsEnabled(true);
    syncModelControls();
  } catch (error) {
    modelStatusEl.dataset.live2d = `小景可动模型加载失败：${error.message}`;
    modelStatusEl.textContent = modelStatusEl.dataset.live2d;
  }
}

function parseSseBlock(block) {
  let eventName = "message";
  const dataLines = [];
  block.split("\n").forEach((line) => {
    if (line.startsWith("event:")) eventName = line.slice(6).trim();
    if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  });
  if (!dataLines.length) return null;
  return { event: eventName, data: JSON.parse(dataLines.join("\n")) };
}

async function consumeSse(response, onEvent) {
  if (!response.body) throw new Error("浏览器不支持流式响应");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const parsed = parseSseBlock(block);
      if (parsed) onEvent(parsed);
      boundary = buffer.indexOf("\n\n");
    }
    if (done) break;
  }
  if (buffer.trim()) {
    const parsed = parseSseBlock(buffer);
    if (parsed) onEvent(parsed);
  }
}

function setModelControlsEnabled(enabled) {
  [modelAutoEl, modelGazeEl, modelMeshEl, modelMicrophoneEl, modelSpeechTestEl, modelResetEl]
    .forEach((button) => { button.disabled = !enabled; });
}

function setModelToggle(button, enabled, onLabel, offLabel) {
  button.setAttribute("aria-pressed", String(enabled));
  button.textContent = enabled ? onLabel : offLabel;
}

function syncModelControls() {
  if (!live2dModel) return;
  const state = live2dModel.getControlState();
  setModelToggle(modelAutoEl, state.autoMotion, "自动动作：开", "自动动作：关");
  setModelToggle(modelGazeEl, state.gazeFollow, "鼠标视线：开", "鼠标视线：关");
  setModelToggle(modelMeshEl, state.meshVisible, "网格：开", "网格：关");
  setModelToggle(
    modelMicrophoneEl,
    state.microphoneEnabled,
    "麦克风口型：开",
    "麦克风口型：关",
  );
  setModelToggle(modelSpeechTestEl, state.speechTest, "说话测试：开", "说话测试：关");
}

modelAutoEl.addEventListener("click", () => {
  live2dModel.setAutoMotion(!live2dModel.getControlState().autoMotion);
  syncModelControls();
});

modelGazeEl.addEventListener("click", () => {
  live2dModel.setGazeFollow(!live2dModel.getControlState().gazeFollow);
  syncModelControls();
});

modelMeshEl.addEventListener("click", () => {
  live2dModel.setMeshVisible(!live2dModel.getControlState().meshVisible);
  syncModelControls();
});

modelSpeechTestEl.addEventListener("click", () => {
  live2dModel.setSpeechTest(!live2dModel.getControlState().speechTest);
  syncModelControls();
});

modelMicrophoneEl.addEventListener("click", async () => {
  const enable = !live2dModel.getControlState().microphoneEnabled;
  modelMicrophoneEl.disabled = true;
  try {
    await live2dModel.setMicrophoneEnabled(enable);
    modelStatusEl.textContent = enable ? "麦克风口型已开启" : modelStatusEl.dataset.live2d;
  } catch (error) {
    modelStatusEl.textContent = `麦克风不可用：${error.message}`;
  } finally {
    modelMicrophoneEl.disabled = false;
    syncModelControls();
  }
});

modelResetEl.addEventListener("click", () => {
  live2dModel.reset();
  modelStatusEl.textContent = "小景参数已复位";
});

function cleanSpeechText(text) {
  return text
    .replace(/```[\s\S]*?```/g, "")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[*_#>~-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function loadVoicePreference() {
  try {
    return localStorage.getItem("aimemory:voice-enabled") !== "false";
  } catch (error) {
    return true;
  }
}

function saveVoicePreference(enabled) {
  try {
    localStorage.setItem("aimemory:voice-enabled", String(enabled));
  } catch (error) {
    // The preference is best-effort; speech remains usable for the current page.
  }
}

class StreamingSpeechPlayer {
  constructor(onStateChange) {
    this.onStateChange = onStateChange;
    this.available = false;
    this.enabled = false;
    this.sampleRate = 32000;
    this.minChunkChars = 16;
    this.softChunkChars = 48;
    this.hardChunkChars = 80;
    this.audioContext = null;
    this.queue = [];
    this.textBuffer = "";
    this.processing = false;
    this.generation = 0;
    this.requestController = null;
    this.sources = new Set();
    this.nextStartTime = 0;
    this.turnId = null;
    this.lastError = null;
  }

  configure({ available, enabled, sampleRate, chunking = {} }) {
    this.available = Boolean(available);
    this.enabled = this.available && Boolean(enabled);
    this.sampleRate = Number(sampleRate) || 32000;
    this.minChunkChars = Number(chunking.min_chars) || this.minChunkChars;
    this.softChunkChars = Number(chunking.soft_chars) || this.softChunkChars;
    this.hardChunkChars = Number(chunking.hard_chars) || this.hardChunkChars;
    if (!this.enabled) this.stop();
    this.notify();
  }

  async prime() {
    if (!this.available || !this.enabled) return;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      this.lastError = "浏览器不支持 Web Audio";
      this.enabled = false;
      this.notify();
      return;
    }
    if (!this.audioContext) this.audioContext = new AudioContextClass();
    if (this.audioContext.state === "suspended") await this.audioContext.resume();
  }

  beginTurn(turnId) {
    this.stop();
    this.turnId = turnId;
    this.textBuffer = "";
    this.lastError = null;
  }

  pushText(delta) {
    if (!this.enabled || !delta) return;
    this.textBuffer += delta;
    const boundaryPattern = /[。！？!?；;\n]/g;
    let match;
    let consumed = 0;
    while ((match = boundaryPattern.exec(this.textBuffer)) !== null) {
      const end = match.index + match[0].length;
      this.enqueue(this.textBuffer.slice(consumed, end));
      consumed = end;
    }
    if (consumed) this.textBuffer = this.textBuffer.slice(consumed);
    this.drainLatencyChunks();
  }

  drainLatencyChunks() {
    while (Array.from(this.textBuffer).length >= this.softChunkChars) {
      const characters = Array.from(this.textBuffer);
      const searchEnd = Math.min(characters.length, this.hardChunkChars);
      let boundary = -1;
      for (let index = this.minChunkChars; index < searchEnd; index += 1) {
        if ("，,、：:".includes(characters[index])) boundary = index + 1;
      }
      if (boundary < 0 && characters.length >= this.hardChunkChars) {
        boundary = this.softChunkChars;
      }
      if (boundary < 0) return;
      this.enqueue(characters.slice(0, boundary).join(""));
      this.textBuffer = characters.slice(boundary).join("");
    }
  }

  flush() {
    if (this.textBuffer) this.enqueue(this.textBuffer);
    this.textBuffer = "";
  }

  enqueue(text) {
    const cleaned = cleanSpeechText(text);
    if (!this.enabled || !cleaned) return;
    const characters = Array.from(cleaned);
    for (let offset = 0; offset < characters.length; offset += this.hardChunkChars) {
      this.queue.push({
        text: characters.slice(offset, offset + this.hardChunkChars).join(""),
        turnId: this.turnId,
      });
    }
    this.processQueue();
    this.notify();
  }

  async processQueue() {
    if (this.processing || !this.enabled) return;
    this.processing = true;
    const generation = this.generation;
    try {
      await this.prime();
      while (this.queue.length && generation === this.generation && this.enabled) {
        const item = this.queue.shift();
        await this.synthesize(item, generation);
      }
    } catch (error) {
      if (error.name !== "AbortError" && generation === this.generation) {
        this.lastError = error.message || "语音生成失败";
        this.queue = [];
      }
    } finally {
      if (generation === this.generation) {
        this.processing = false;
        this.requestController = null;
      }
      this.notify();
    }
  }

  async synthesize(item, generation) {
    let lastError;
    for (let attempt = 0; attempt <= 1; attempt += 1) {
      try {
        await this.synthesizeAttempt(item, generation, attempt);
        return;
      } catch (error) {
        lastError = error;
        const retryableStatus = [409, 502, 503].includes(error.status);
        const retryableNetworkError = !error.status && error.name !== "AbortError";
        if (
          generation !== this.generation ||
          attempt >= 1 ||
          Number(error.audioBytes || 0) > 0 ||
          (!retryableStatus && !retryableNetworkError)
        ) {
          throw error;
        }
        await new Promise((resolve) => setTimeout(resolve, 180));
      }
    }
    throw lastError;
  }

  async synthesizeAttempt(item, generation, attempt) {
    const controller = new AbortController();
    this.requestController = controller;
    const response = await apiFetch("/v1/speech/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({ text: item.text, turn_id: item.turnId, attempt }),
    });
    if (!response.ok) {
      const error = new Error(`语音服务 HTTP ${response.status}`);
      error.status = response.status;
      error.audioBytes = 0;
      throw error;
    }
    if (!response.body) throw new Error("浏览器不支持音频流");
    const sampleRate = Number(response.headers.get("X-Audio-Sample-Rate")) || this.sampleRate;
    const reader = response.body.getReader();
    let carry = new Uint8Array();
    let receivedBytes = 0;
    try {
      while (generation === this.generation) {
        const { value, done } = await reader.read();
        if (done) break;
        const incoming = value || new Uint8Array();
        receivedBytes += incoming.length;
        const bytes = new Uint8Array(carry.length + incoming.length);
        bytes.set(carry);
        bytes.set(incoming, carry.length);
        const usableLength = bytes.length - (bytes.length % 2);
        if (usableLength) this.schedulePcm(bytes.subarray(0, usableLength), sampleRate, generation);
        carry = bytes.slice(usableLength);
      }
    } catch (error) {
      error.audioBytes = receivedBytes;
      throw error;
    }
    if (generation === this.generation && receivedBytes === 0) {
      throw new Error("语音服务返回了空音频");
    }
  }

  schedulePcm(bytes, sampleRate, generation) {
    if (!this.audioContext || generation !== this.generation) return;
    const sampleCount = bytes.byteLength / 2;
    const audioBuffer = this.audioContext.createBuffer(1, sampleCount, sampleRate);
    const channel = audioBuffer.getChannelData(0);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let index = 0; index < sampleCount; index += 1) {
      channel[index] = view.getInt16(index * 2, true) / 32768;
    }
    const source = this.audioContext.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(this.audioContext.destination);
    const startAt = Math.max(this.nextStartTime, this.audioContext.currentTime + 0.03);
    this.nextStartTime = startAt + audioBuffer.duration;
    this.sources.add(source);
    source.onended = () => {
      this.sources.delete(source);
      this.notify();
    };
    source.start(startAt);
    this.notify();
  }

  stop() {
    this.generation += 1;
    this.queue = [];
    this.textBuffer = "";
    if (this.requestController) this.requestController.abort();
    this.requestController = null;
    this.processing = false;
    this.sources.forEach((source) => {
      try {
        source.stop();
      } catch (error) {
        // The source may already have ended.
      }
    });
    this.sources.clear();
    this.nextStartTime = this.audioContext ? this.audioContext.currentTime : 0;
    this.notify();
  }

  get busy() {
    return this.processing || this.queue.length > 0 || this.sources.size > 0;
  }

  notify() {
    this.onStateChange({
      available: this.available,
      enabled: this.enabled,
      busy: this.busy,
      error: this.lastError,
    });
  }
}

const speechPlayer = new StreamingSpeechPlayer(({ available, enabled, busy, error }) => {
  if (live2dModel) live2dModel.setSpeaking(busy);
  voiceToggleEl.disabled = !available;
  voiceToggleEl.setAttribute("aria-pressed", String(enabled));
  voiceToggleEl.textContent = enabled ? "语音：开" : "语音：关";
  stopSpeechEl.hidden = !busy || Boolean(activeChatController);
  voiceStatusEl.textContent = error
    ? `语音已降级：${error}`
    : available
      ? enabled
        ? busy
          ? "小景正在说话"
          : "流式语音已开启"
        : "流式语音已关闭"
      : "语音服务未配置";
});

function buildCurrentTranscript() {
  const selected = [];
  let usedChars = 0;
  for (let index = transcript.length - 1; index >= 0; index -= 1) {
    if (selected.length >= CURRENT_TRANSCRIPT_MAX_ITEMS) break;
    const item = transcript[index];
    if (!item || typeof item.content !== "string") continue;
    const remaining = CURRENT_TRANSCRIPT_MAX_CHARS - usedChars;
    if (remaining <= 0) break;
    const content = item.content.length > remaining ? item.content.slice(-remaining) : item.content;
    selected.unshift({ ...item, content });
    usedChars += content.length;
  }
  return selected;
}

async function sendMessage(message, requestedTurnId = null) {
  if (activeChatController) return;
  const currentTranscript = buildCurrentTranscript();
  const turnId = requestedTurnId || createTurnId();
  speechPlayer.beginTurn(turnId);
  speechPlayer.prime().catch(() => {});
  const userItem = appendMessage("user", message, { persist: false });
  const thinking = appendMessage("system", "等我一下……", { persist: false });
  const controller = new AbortController();
  activeChatController = controller;
  setChatBusy(true);
  let streamedReply = "";
  let completed = false;

  try {
    const response = await apiFetch("/v1/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        user_id: USER_ID,
        session_id: SESSION_ID,
        turn_id: turnId,
        message,
        current_transcript: currentTranscript,
      }),
    });
    if (response.status === 409) throw new Error("上一条消息仍在生成");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    await consumeSse(response, ({ event, data }) => {
      if (event === "delta") {
        streamedReply += data.text || "";
        previewStreamingMessage(thinking, streamedReply);
        speechPlayer.pushText(data.text || "");
      } else if (event === "done") {
        if (data.turn_id !== turnId) throw new Error("回复轮次校验失败");
        completed = true;
        streamedReply = data.reply || streamedReply;
        speechPlayer.flush();
      } else if (event === "error") {
        throw new Error(data.message || "生成中断");
      }
    });
    if (!completed) throw new Error("流式响应未正常结束");
    updateMessage(thinking, "assistant", streamedReply);
    commitExchange(userItem, thinking, message, streamedReply, turnId);
    retryableTurn = null;
    checkApi();
    refreshRelationshipState();
    if (live2dModel) live2dModel.react();
  } catch (error) {
    speechPlayer.stop();
    if (error.name === "AbortError") {
      retryableTurn = null;
      updateMessage(
        thinking,
        streamedReply ? "assistant" : "system",
        streamedReply ? `${streamedReply}\n\n（已停止）` : "已停止生成。",
      );
    } else if (streamedReply) {
      retryableTurn = { message, turnId };
      updateMessage(thinking, "assistant", streamedReply);
      appendMessage("system", `生成中断：${error.message}`);
    } else {
      retryableTurn = { message, turnId };
      updateMessage(thinking, "system", `发送失败：${error.message}`);
    }
  } finally {
    if (activeChatController === controller) {
      activeChatController = null;
      setChatBusy(false);
      speechPlayer.notify();
      inputEl.focus();
    }
  }
}

formEl.addEventListener("submit", (event) => {
  event.preventDefault();
  const message = inputEl.value.trim();
  if (!message) return;
  if (activeChatController) return;
  inputEl.value = "";
  const retryTurnId = retryableTurn?.message === message ? retryableTurn.turnId : null;
  sendMessage(message, retryTurnId);
});

stopGenerationEl.addEventListener("click", () => {
  if (activeChatController) activeChatController.abort();
  speechPlayer.stop();
});

voiceToggleEl.addEventListener("click", async () => {
  voiceEnabled = !speechPlayer.enabled;
  saveVoicePreference(voiceEnabled);
  speechPlayer.configure({
    available: speechPlayer.available,
    enabled: voiceEnabled,
    sampleRate: speechPlayer.sampleRate,
  });
  if (voiceEnabled) await speechPlayer.prime();
});

stopSpeechEl.addEventListener("click", () => speechPlayer.stop());

apiKeyFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  const apiKey = apiKeyInputEl.value.trim();
  const model = modelInputEl.value.trim() || "gpt-5.5";
  const baseUrl = baseUrlInputEl.value.trim() || "https://api.sailapi.top/v1";
  if (!apiKey) return;

  apiKeyFormEl.querySelector("button").disabled = true;
  try {
    await saveApiKey(apiKey, model, baseUrl);
    apiKeyInputEl.value = "";
    appendMessage("system", `API Key、模型 ${model} 和 Base URL 已保存。发送下一条消息时会验证 API 是否可用。`);
    await checkApi();
  } catch (error) {
    appendMessage("system", `API Key 保存失败：${error.message}`);
  } finally {
    apiKeyFormEl.querySelector("button").disabled = false;
  }
});

authFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  const token = authTokenInputEl.value.trim();
  if (!token) return;
  const button = authFormEl.querySelector("button");
  button.disabled = true;
  authStatusEl.textContent = "正在验证...";
  try {
    const response = await fetch("/v1/auth/session", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token}),
    });
    if (!response.ok) throw new Error(response.status === 401 ? "令牌不正确" : `HTTP ${response.status}`);
    authTokenInputEl.value = "";
    setAuthenticated();
    startApp();
  } catch (error) {
    setAuthenticationRequired(`验证失败：${error.message}`);
  } finally {
    button.disabled = false;
  }
});

function buildEndSessionPayload(reason = "exit", shutdownServer = false) {
  return JSON.stringify({
    user_id: USER_ID,
    session_id: SESSION_ID,
    reason,
    shutdown_server: shutdownServer,
    transcript,
  });
}

function disableChatAfterExit() {
  inputEl.disabled = true;
  formEl.querySelector("button").disabled = true;
  exitSessionEl.disabled = true;
  exitSessionEl.textContent = "已保存";
  voiceToggleEl.disabled = true;
  stopSpeechEl.hidden = true;
  clearSessionState();
}

async function endSessionNow(reason = "manual_exit") {
  if (sessionEnded) return;
  sessionEnded = true;
  speechPlayer.stop();

  exitSessionEl.disabled = true;
  exitSessionEl.textContent = "保存中...";
  const payload = buildEndSessionPayload(reason, true);

  try {
    const response = await apiFetch("/v1/session/end", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const count = data.message_count || 0;
    appendMessage("system", count > 0 ? "本次对话已保存，后端服务即将停止。" : "本次没有新的对话需要保存，后端服务即将停止。");
    disableChatAfterExit();
  } catch (error) {
    sessionEnded = false;
    if (authFormEl.hidden) {
      exitSessionEl.disabled = false;
      exitSessionEl.textContent = "退出并保存";
    }
    appendMessage("system", `保存失败：${error.message}`);
  }
}

function endSessionSilently(reason = "exit") {
  speechPlayer.stop();
  if (sessionEnded) return;
  if (shouldSkipSilentEndForAdminNavigation()) return;
  sessionEnded = true;

  const payload = buildEndSessionPayload(reason, false);
  const blob = new Blob([payload], { type: "application/json" });

  if (navigator.sendBeacon && navigator.sendBeacon("/v1/session/end", blob)) {
    return;
  }

  fetch("/v1/session/end", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: payload,
    keepalive: true,
  }).catch(() => {});
}

exitSessionEl.addEventListener("click", () => endSessionNow("manual_exit"));
if (adminEntryEl) {
  adminEntryEl.addEventListener("click", () => {
    try {
      sessionStorage.setItem(ADMIN_NAVIGATION_KEY, String(Date.now()));
      persistSessionState();
    } catch (error) {
      // Navigation should not be blocked if storage is unavailable.
    }
  });
}
window.addEventListener("pagehide", () => {
  if (live2dModel) live2dModel.setMicrophoneEnabled(false);
  endSessionSilently("pagehide");
});
window.addEventListener("beforeunload", () => endSessionSilently("beforeunload"));

function startApp() {
  if (appStarted) return;
  appStarted = true;
  restoreTranscript();
  if (!transcript.length) {
    appendOpeningGreeting();
  }
  checkApi();
  refreshRelationshipState();
}

async function initializeAuthentication() {
  setAuthenticationRequired("正在验证本地会话...");
  try {
    const response = await fetch("/v1/auth/status");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.configured) {
      setAuthenticationRequired("未配置管理员令牌，请重新运行启动脚本");
      return;
    }
    if (!data.authenticated) {
      setAuthenticationRequired();
      return;
    }
    setAuthenticated();
    startApp();
  } catch (error) {
    setAuthenticationRequired(`验证服务不可用：${error.message}`);
  }
}

initLive2D();
initializeAuthentication();
