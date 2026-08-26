import { PuppetRenderer } from "./engine.js";

class ParameterController {
  constructor(definitions) {
    this.definitions = new Map(definitions.map((item) => [item.id, item]));
    this.values = Object.fromEntries(definitions.map((item) => [item.id, item.default]));
    this.targets = { ...this.values };
  }

  set(id, value, immediate = false) {
    const definition = this.definitions.get(id);
    if (!definition) return;
    const clamped = Math.max(definition.min, Math.min(definition.max, value));
    this.targets[id] = clamped;
    if (immediate) this.values[id] = clamped;
  }

  reset() {
    for (const [id, definition] of this.definitions) this.set(id, definition.default);
  }

  tick(delta) {
    const blend = 1 - Math.exp(-delta * 13);
    for (const id of this.definitions.keys()) {
      this.values[id] += (this.targets[id] - this.values[id]) * blend;
    }
  }
}

function createBlinker() {
  let next = performance.now() / 1000 + 2.1;
  return (now) => {
    if (now > next + 0.18) next = now + 2.4 + Math.random() * 2.8;
    const elapsed = now - next;
    if (elapsed < 0 || elapsed > 0.18) return 1;
    const phase = elapsed / 0.18;
    return phase < 0.48 ? 1 - phase / 0.48 : (phase - 0.48) / 0.52;
  };
}

function speechEnvelope(elapsed) {
  const syllable = Math.max(0, Math.sin(elapsed * 18.2));
  return {
    open: Math.min(0.82, 0.035 + Math.pow(syllable, 0.72) * 0.68),
    form: Math.sin(elapsed * 7.4 + 0.35) * 0.14,
  };
}

export class XiaojingPuppet {
  static async create(canvas, modelUrl) {
    const renderer = await PuppetRenderer.create(canvas, modelUrl);
    return new XiaojingPuppet(canvas, renderer);
  }

  constructor(canvas, renderer) {
    this.canvas = canvas;
    this.renderer = renderer;
    this.controller = new ParameterController(renderer.model.parameters);
    this.pointer = { active: false, x: 0, y: 0 };
    this.autoMotion = true;
    this.gazeFollow = true;
    this.speaking = false;
    this.speakingStartedAt = 0;
    this.speechTest = false;
    this.speechTestStartedAt = 0;
    this.microphoneStop = null;
    this.microphoneVolume = 0;
    this.speechEnergy = 0;
    this.reactionUntil = 0;
    this.blink = createBlinker();
    this.lastFrame = performance.now();

    const updatePointer = (event) => {
      const rect = canvas.getBoundingClientRect();
      this.pointer.x = Math.max(-1, Math.min(1, ((event.clientX - rect.left) / rect.width) * 2 - 1));
      this.pointer.y = Math.max(-1, Math.min(1, ((event.clientY - rect.top) / rect.height) * 2 - 1));
      this.pointer.active = true;
    };
    canvas.addEventListener("pointermove", updatePointer);
    canvas.addEventListener("pointerdown", updatePointer);
    canvas.addEventListener("pointerleave", () => { this.pointer.active = false; });

    requestAnimationFrame((timestamp) => this.frame(timestamp));
  }

  setAutoMotion(enabled) {
    this.autoMotion = Boolean(enabled);
  }

  setGazeFollow(enabled) {
    this.gazeFollow = Boolean(enabled);
    if (!this.gazeFollow) this.pointer.active = false;
  }

  setMeshVisible(visible) {
    this.renderer.debugMesh = Boolean(visible);
  }

  setSpeechTest(enabled) {
    this.speechTest = Boolean(enabled);
    this.speechTestStartedAt = performance.now() / 1000;
    if (this.speechTest && this.microphoneStop) this.setMicrophoneEnabled(false);
  }

  async setMicrophoneEnabled(enabled) {
    if (!enabled) {
      if (this.microphoneStop) this.microphoneStop();
      return false;
    }
    if (this.microphoneStop) return true;

    this.setSpeechTest(false);
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("浏览器不支持麦克风输入");
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      stream.getTracks().forEach((track) => track.stop());
      throw new Error("浏览器不支持 Web Audio");
    }
    const context = new AudioContextClass();
    if (context.state === "suspended") await context.resume();
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    let active = true;
    const sample = () => {
      if (!active) return;
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (const byte of data) {
        const normalized = (byte - 128) / 128;
        sum += normalized * normalized;
      }
      this.microphoneVolume = Math.min(1, Math.sqrt(sum / data.length) * 5.5);
      requestAnimationFrame(sample);
    };
    this.microphoneStop = () => {
      active = false;
      this.microphoneStop = null;
      this.microphoneVolume = 0;
      stream.getTracks().forEach((track) => track.stop());
      context.close();
    };
    sample();
    return true;
  }

  reset() {
    this.controller.reset();
  }

  getControlState() {
    return {
      autoMotion: this.autoMotion,
      gazeFollow: this.gazeFollow,
      meshVisible: this.renderer.debugMesh,
      microphoneEnabled: Boolean(this.microphoneStop),
      speechTest: this.speechTest,
    };
  }

  setSpeaking(speaking) {
    const next = Boolean(speaking);
    if (next && !this.speaking) this.speakingStartedAt = performance.now() / 1000;
    this.speaking = next;
    if (!next) {
      this.controller.set("ParamMouthOpenY", 0);
      this.controller.set("ParamMouthForm", 0);
    }
  }

  react() {
    this.reactionUntil = performance.now() / 1000 + 0.9;
  }

  frame(timestamp) {
    const delta = Math.min(0.05, (timestamp - this.lastFrame) / 1000);
    const now = timestamp / 1000;
    this.lastFrame = timestamp;

    const speaking = this.speaking || this.speechTest || Boolean(this.microphoneStop);
    let speech = { open: 0, form: 0 };
    if (this.speechTest) speech = speechEnvelope(now - this.speechTestStartedAt);
    else if (this.microphoneStop) speech = { open: this.microphoneVolume, form: 0 };
    else if (this.speaking) speech = speechEnvelope(now - this.speakingStartedAt);
    const speechResponse = speech.open > this.speechEnergy ? 6.5 : 2.1;
    this.speechEnergy += (speech.open - this.speechEnergy) * (1 - Math.exp(-delta * speechResponse));
    const speechRock = speaking ? Math.sin(now * 2.25 + 0.45) * this.speechEnergy : 0;
    const speechNod = speaking
      ? this.speechEnergy * (0.9 + Math.sin(now * 3.15 + 0.2) * 0.48)
      : 0;
    const idlePeriod = this.renderer.model.behaviors.idle?.period ?? 5.8;
    const swayPhase = now * Math.PI * 2 / idlePeriod;
    const bodySway = this.autoMotion
      ? Math.sin(swayPhase) + Math.sin(swayPhase * 2 + 0.7) * 0.12
      : 0;
    const bodyLean = this.autoMotion ? Math.sin(swayPhase + 0.08) : 0;
    const bodyVelocity = this.autoMotion
      ? Math.cos(swayPhase) + Math.cos(swayPhase * 2 + 0.7) * 0.24
      : 0;
    const reaction = Math.max(0, Math.min(1, (this.reactionUntil - now) / 0.3));

    if (this.gazeFollow && this.pointer.active) {
      this.controller.set("ParamAngleX", this.pointer.x * 22);
      this.controller.set("ParamAngleY", this.pointer.y * 16 + speechNod);
      this.controller.set("ParamEyeBallX", this.pointer.x);
      this.controller.set("ParamEyeBallY", this.pointer.y);
    } else if (this.autoMotion || speaking || reaction) {
      const faceDrift = this.autoMotion ? Math.sin(now * 0.43 + 0.9) : 0;
      this.controller.set("ParamAngleX", bodySway * 1.45 + faceDrift * 0.9);
      this.controller.set("ParamAngleY", -bodyLean * 0.58 + faceDrift * 0.55 + speechNod);
      this.controller.set("ParamEyeBallX", bodySway * 0.1 + Math.sin(now * 0.31) * 0.08);
      this.controller.set("ParamEyeBallY", Math.sin(now * 0.27 + 0.8) * 0.08);
    }

    const eyeOpen = this.autoMotion || speaking ? this.blink(now) : 1;
    const idleBreath = this.autoMotion ? (Math.sin(now * Math.PI * 2 / 4.2) + 1) / 2 : 0.5;
    this.controller.set("ParamEyeLOpen", eyeOpen, true);
    this.controller.set("ParamEyeROpen", eyeOpen, true);
    this.controller.set("ParamBrowLY", reaction * 0.28);
    this.controller.set("ParamBrowRY", reaction * 0.28);
    this.controller.set("ParamBreath", Math.min(1, idleBreath + this.speechEnergy * 0.16), true);
    this.controller.set("ParamBodyAngleX", bodySway * 2.5 + speechRock);
    this.controller.set("ParamBodyAngleZ", bodyLean * 2.25 + speechRock * 1.15);
    this.controller.set("ParamAngleZ", -bodyLean * 0.72 - speechRock * 0.45 - reaction * 3.2);
    this.controller.set("ParamSkirtSway", bodySway * 0.16 - bodyVelocity * 0.1 - speechRock * 0.035);
    this.controller.set(
      "ParamArmSwing",
      (this.autoMotion ? Math.sin(swayPhase - 0.18) * 0.15 : 0) + speechRock * 0.12,
    );
    this.controller.set(
      "ParamHairSwayX",
      (this.autoMotion ? Math.sin(swayPhase - 0.48) * 0.11 : 0) - speechRock * 0.08,
    );
    this.controller.set("ParamMouthOpenY", speech.open, true);
    this.controller.set("ParamMouthForm", speech.form, true);

    this.controller.tick(delta);
    this.renderer.render(this.controller.values, delta);
    requestAnimationFrame((nextTimestamp) => this.frame(nextTimestamp));
  }
}
