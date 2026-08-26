const { test, expect } = require("@playwright/test");

async function installMockApi(
  page,
  {
    interruptFirstChat = false,
    conflictFirstChat = false,
    speechEnabled = false,
    slowSpeech = false,
    failFirstSpeech = false,
    authenticated = true,
    microphoneAvailable = false,
  } = {},
) {
  await page.addInitScript(({
    interruptFirst,
    conflictFirst,
    enableSpeech,
    delaySpeech,
    failSpeechOnce,
    isAuthenticated,
    enableMicrophone,
  }) => {
    const encoder = new TextEncoder();
    const nativeFetch = window.fetch.bind(window);
    window.__chatRequests = [];
    window.__speechRequests = [];
    window.__speechAborts = 0;
    window.__beacons = [];
    if (enableSpeech || enableMicrophone) {
      class MockAudioContext {
        constructor() {
          this.currentTime = 0;
          this.destination = {};
          this.state = "running";
        }

        async resume() {}

        async close() {}

        createMediaStreamSource() {
          return { connect() {} };
        }

        createAnalyser() {
          return {
            fftSize: 512,
            getByteTimeDomainData(data) { data.fill(128); },
          };
        }

        createBuffer(channels, length, sampleRate) {
          const data = new Float32Array(length);
          return {
            duration: length / sampleRate,
            getChannelData: () => data,
          };
        }

        createBufferSource() {
          const source = {
            connect() {},
            start() {
              setTimeout(() => source.onended?.(), 0);
            },
            stop() {
              source.onended?.();
            },
            onended: null,
          };
          return source;
        }
      }
      window.AudioContext = MockAudioContext;
    }
    if (enableMicrophone) {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: {
          async getUserMedia() {
            return { getTracks: () => [{ stop() {} }] };
          },
        },
      });
    }
    Object.defineProperty(navigator, "sendBeacon", {
      configurable: true,
      value: (url, body) => {
        window.__beacons.push({ url, body });
        return true;
      },
    });

    function jsonResponse(data, status = 200) {
      return new Response(JSON.stringify(data), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }

    function sseResponse(request, interrupted) {
      const signal = request.signal;
      const stream = new ReadableStream({
        start(controller) {
          if (enableSpeech) {
            controller.enqueue(encoder.encode('event: delta\ndata: {"text":"第一句。"}\n\n'));
            const timer = setTimeout(() => {
              controller.enqueue(encoder.encode('event: delta\ndata: {"text":"第二句。"}\n\n'));
              controller.enqueue(
                encoder.encode(
                  `event: done\ndata: ${JSON.stringify({
                    turn_id: request.body.turn_id,
                    reply: "第一句。第二句。",
                    decision: { action: "none", reason: "archive_review_only", memory: null },
                    retrieved_memories: [],
                    retrieval_trace: null,
                  })}\n\n`,
                ),
              );
              controller.close();
            }, 800);
            signal.addEventListener(
              "abort",
              () => {
                clearTimeout(timer);
                controller.error(new DOMException("Aborted", "AbortError"));
              },
              { once: true },
            );
            return;
          }
          controller.enqueue(encoder.encode('event: delta\ndata: {"text":"半截"}\n\n'));
          if (interrupted) {
            const timer = setTimeout(() => controller.close(), 30_000);
            signal.addEventListener(
              "abort",
              () => {
                clearTimeout(timer);
                controller.error(new DOMException("Aborted", "AbortError"));
              },
              { once: true },
            );
            return;
          }
          controller.enqueue(encoder.encode('event: delta\ndata: {"text":"回复"}\n\n'));
          controller.enqueue(
            encoder.encode(
              `event: done\ndata: ${JSON.stringify({
                turn_id: request.body.turn_id,
                reply: "半截回复",
                decision: { action: "none", reason: "archive_review_only", memory: null },
                retrieved_memories: [],
                retrieval_trace: null,
              })}\n\n`,
            ),
          );
          controller.close();
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    }

    window.fetch = async (input, init = {}) => {
      const url = typeof input === "string" ? input : input.url;
      const path = new URL(url, window.location.origin).pathname;
      if (path.startsWith("/web/models/")) return nativeFetch(input, init);
      if (path === "/v1/auth/status") {
        return jsonResponse({ configured: true, authenticated: isAuthenticated });
      }
      if (path === "/v1/opening-greeting") return jsonResponse({ greeting: "测试问候" });
      if (path === "/v1/status") {
        return jsonResponse({
          llm: {
            key_detected: true,
            key_source: "test",
            model: "test-model",
            base_url: "https://example.test/v1",
            last_success: null,
            last_error: null,
          },
          speech: {
            enabled: enableSpeech,
            configured: enableSpeech,
            sample_rate: 32000,
          },
        });
      }
      if (path.startsWith("/v1/relationship-state/")) {
        return jsonResponse({ stage: "new", label: "熟人安全", affinity: 20, trust: 20, stability: 20 });
      }
      if (path === "/v1/chat/stream") {
        const request = {
          body: JSON.parse(init.body),
          signal: init.signal,
        };
        window.__chatRequests.push(request.body);
        if (conflictFirst && window.__chatRequests.length === 1) {
          return jsonResponse({ detail: "This session already has an active chat request" }, 409);
        }
        return sseResponse(request, interruptFirst && window.__chatRequests.length === 1);
      }
      if (path === "/v1/speech/stream") {
        window.__speechRequests.push(JSON.parse(init.body));
        if (failSpeechOnce && window.__speechRequests.length === 1) {
          return jsonResponse({ detail: "temporary speech failure" }, 503);
        }
        if (delaySpeech) {
          const stream = new ReadableStream({
            start(controller) {
              controller.enqueue(new Uint8Array([1, 0, 2, 0]));
              const timer = setTimeout(() => controller.close(), 30_000);
              init.signal.addEventListener(
                "abort",
                () => {
                  clearTimeout(timer);
                  window.__speechAborts += 1;
                  controller.error(new DOMException("Aborted", "AbortError"));
                },
                { once: true },
              );
            },
          });
          return new Response(stream, {
            headers: {
              "Content-Type": "audio/L16",
              "X-Audio-Sample-Rate": "32000",
            },
          });
        }
        return new Response(new Uint8Array([1, 0, 2, 0]), {
          headers: {
            "Content-Type": "audio/L16",
            "X-Audio-Sample-Rate": "32000",
          },
        });
      }
      return jsonResponse({ detail: `Unhandled mock endpoint: ${path}` }, 500);
    };
  }, {
    interruptFirst: interruptFirstChat,
    conflictFirst: conflictFirstChat,
    enableSpeech: speechEnabled,
    delaySpeech: slowSpeech,
    failSpeechOnce: failFirstSpeech,
    isAuthenticated: authenticated,
    enableMicrophone: microphoneAvailable,
  });
  await page.route("https://cdn.jsdelivr.net/**", (route) => route.abort());
}

async function openChat(page) {
  await page.goto("/");
  await expect(page.locator("#message-input")).toBeEnabled();
  await expect(page.locator("#messages")).toContainText("测试问候");
}

test("local Xiaojing puppet model loads without a CDN", async ({ page }) => {
  await installMockApi(page, { microphoneAvailable: true });
  await openChat(page);

  await expect(page.locator("#model-status")).toHaveText("小景可动模型已加载");
  await expect(page.locator("#live2d-canvas")).toHaveAttribute("data-puppet-ready", "true");
  await expect(page.locator("#xiaojing-portrait")).toBeHidden();

  await expect(page.locator("#model-auto")).toBeEnabled();
  await page.locator("#model-auto").click();
  await expect(page.locator("#model-auto")).toHaveText("自动动作：关");
  await page.locator("#model-gaze").click();
  await expect(page.locator("#model-gaze")).toHaveText("鼠标视线：关");
  await page.locator("#model-mesh").click();
  await expect(page.locator("#model-mesh")).toHaveText("网格：开");
  await page.locator("#model-speech-test").click();
  await expect(page.locator("#model-speech-test")).toHaveText("说话测试：开");
  await page.locator("#model-speech-test").click();
  await page.locator("#model-microphone").click();
  await expect(page.locator("#model-microphone")).toHaveText("麦克风口型：开");
  await page.locator("#model-microphone").click();
  await expect(page.locator("#model-microphone")).toHaveText("麦克风口型：关");
  await page.locator("#model-reset").click();
  await expect(page.locator("#model-status")).toHaveText("小景参数已复位");
});

test("local Xiaojing puppet also loads before authentication", async ({ page }) => {
  await installMockApi(page, { authenticated: false });
  await page.goto("/");

  await expect(page.locator("#auth-form")).toBeVisible();
  await expect(page.locator("#model-status")).toHaveText("小景可动模型已加载");
  await expect(page.locator("#live2d-canvas")).toHaveAttribute("data-puppet-ready", "true");
});

test("done acknowledgement commits one complete exchange", async ({ page }) => {
  await installMockApi(page);
  await openChat(page);

  await page.locator("#message-input").fill("测试消息");
  await page.locator("#chat-form").press("Enter");
  await expect(page.locator("#messages")).toContainText("半截回复");
  await expect(page.locator("#stop-generation")).toBeHidden();

  const state = await page.evaluate(() => JSON.parse(sessionStorage.getItem("aimemory:live2d-session")));
  expect(state.transcript.map((item) => [item.role, item.content])).toEqual([
    ["assistant", "测试问候"],
    ["user", "测试消息"],
    ["assistant", "半截回复"],
  ]);
  expect(state.transcript[1].turn_id).toBeTruthy();
  expect(state.transcript[2].turn_id).toBe(state.transcript[1].turn_id);

  await page.reload();
  await expect(page.locator("#messages")).toContainText("测试消息");
  await expect(page.locator("#messages")).toContainText("半截回复");
});

test("cancelled preview is visible but excluded from persisted and next-turn context", async ({ page }) => {
  await installMockApi(page, { interruptFirstChat: true });
  await openChat(page);

  await page.locator("#message-input").fill("会被取消的消息");
  await page.locator("#chat-form").press("Enter");
  await expect(page.locator("#messages")).toContainText("半截");
  await page.locator("#stop-generation").click();
  await expect(page.locator("#messages")).toContainText("（已停止）");

  let state = await page.evaluate(() => JSON.parse(sessionStorage.getItem("aimemory:live2d-session")));
  expect(state.transcript.map((item) => item.content)).toEqual(["测试问候"]);

  await page.locator("#message-input").fill("下一条消息");
  await page.locator("#chat-form").press("Enter");
  await expect(page.locator("#messages")).toContainText("半截回复");

  const requests = await page.evaluate(() => window.__chatRequests);
  expect(requests[1].current_transcript.map((item) => item.content)).toEqual(["测试问候"]);
  state = await page.evaluate(() => JSON.parse(sessionStorage.getItem("aimemory:live2d-session")));
  expect(state.transcript.map((item) => item.content)).toEqual([
    "测试问候",
    "下一条消息",
    "半截回复",
  ]);

  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  const beacon = await page.evaluate(async () => ({
    url: window.__beacons[0].url,
    payload: JSON.parse(await window.__beacons[0].body.text()),
  }));
  expect(beacon.url).toBe("/v1/session/end");
  expect(beacon.payload.transcript.map((item) => item.content)).toEqual([
    "测试问候",
    "下一条消息",
    "半截回复",
  ]);
});

test("same-session conflict is shown without committing a turn", async ({ page }) => {
  await installMockApi(page, { conflictFirstChat: true });
  await openChat(page);

  await page.locator("#message-input").fill("冲突消息");
  await page.locator("#chat-form").press("Enter");
  await expect(page.locator("#messages")).toContainText("发送失败：上一条消息仍在生成");

  const state = await page.evaluate(() => JSON.parse(sessionStorage.getItem("aimemory:live2d-session")));
  expect(state.transcript.map((item) => item.content)).toEqual(["测试问候"]);

  await page.locator("#message-input").fill("冲突消息");
  await page.locator("#chat-form").press("Enter");
  await expect(page.locator("#messages")).toContainText("半截回复");
  const requests = await page.evaluate(() => window.__chatRequests);
  expect(requests[1].turn_id).toBe(requests[0].turn_id);
});

test("speech synthesis starts on a completed sentence before text streaming finishes", async ({ page }) => {
  await installMockApi(page, { speechEnabled: true });
  await openChat(page);
  await expect(page.locator("#voice-toggle")).toHaveText("语音：开");

  await page.locator("#message-input").fill("请说两句话");
  await page.locator("#chat-form").press("Enter");

  await expect.poll(async () => page.evaluate(() => window.__speechRequests.length)).toBe(1);
  await expect(page.locator("#stop-generation")).toBeVisible();
  await expect(page.locator("#messages")).toContainText("第一句。第二句。");
  await expect.poll(async () => page.evaluate(() => window.__speechRequests.length)).toBe(2);

  const requests = await page.evaluate(() => window.__speechRequests);
  expect(requests.map((request) => request.text)).toEqual(["第一句。", "\u7b2c\u4e8c\u53e5\u3002"]);
  expect(requests[0].turn_id).toBe(requests[1].turn_id);
});

test("stopping text generation also aborts speech and clears playback", async ({ page }) => {
  await installMockApi(page, { speechEnabled: true, slowSpeech: true });
  await openChat(page);

  await page.locator("#message-input").fill("停止这一轮");
  await page.locator("#chat-form").press("Enter");
  await expect.poll(async () => page.evaluate(() => window.__speechRequests.length)).toBe(1);
  await page.locator("#stop-generation").click();

  await expect(page.locator("#messages")).toContainText("（已停止）");
  await expect.poll(async () => page.evaluate(() => window.__speechAborts)).toBe(1);
  await expect(page.locator("#stop-speech")).toBeHidden();
});

test("speech retries once before any audio is played", async ({ page }) => {
  await installMockApi(page, { speechEnabled: true, failFirstSpeech: true });
  await openChat(page);

  await page.locator("#message-input").fill("retry speech");
  await page.locator("#chat-form").press("Enter");

  await expect.poll(async () => page.evaluate(() => window.__speechRequests.length)).toBeGreaterThanOrEqual(2);
  const requests = await page.evaluate(() => window.__speechRequests.slice(0, 2));
  expect(requests[0].text).toBe(requests[1].text);
  expect(requests.map((request) => request.attempt)).toEqual([0, 1]);
});
