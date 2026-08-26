const USER_ID = "live2d_user";

const state = {
  reviewStatus: null,
  ordinaryMemories: [],
  relationshipMemories: [],
  personaDocs: [],
  relationshipState: null,
  generationMetrics: null,
  speechMetrics: null,
  runtimeBackups: [],
  selectedArchive: null,
  reviewCase: null,
};

const statusEl = document.querySelector("#admin-status");
const authSectionEl = document.querySelector("#admin-auth");
const authFormEl = document.querySelector("#admin-auth-form");
const authTokenInputEl = document.querySelector("#admin-token-input");
const authStatusEl = document.querySelector("#admin-auth-status");
const adminContentEl = document.querySelector("#admin-content");
const logoutEl = document.querySelector("#admin-logout");
const sessionsBodyEl = document.querySelector("#sessions-body");
const sessionFilterEl = document.querySelector("#session-filter");
const ordinaryMemoriesListEl = document.querySelector("#ordinary-memories-list");
const relationshipMemoriesListEl = document.querySelector("#relationship-memories-list");
const personaDocsEl = document.querySelector("#persona-docs");
const chatLinkEl = document.querySelector(".chat-link");
const reviewFilterEl = document.querySelector("#review-filter");
const reviewSearchEl = document.querySelector("#review-search");
const reviewListCountEl = document.querySelector("#review-list-count");
const reviewArchiveListEl = document.querySelector("#review-archive-list");
const reviewKickerEl = document.querySelector("#review-kicker");
const reviewTitleEl = document.querySelector("#review-title");
const reviewBadgeEl = document.querySelector("#review-badge");
const reviewTurnsEl = document.querySelector("#review-turns");
const reviewTurnCountEl = document.querySelector("#review-turn-count");
const reviewAnalyzeEl = document.querySelector("#review-analyze");
const reviewApplyEl = document.querySelector("#review-apply");
const reviewSaveEl = document.querySelector("#review-save");
const reviewModelEl = document.querySelector("#review-model");
const reviewSummaryEl = document.querySelector("#review-summary");
const reviewProposalsEl = document.querySelector("#review-proposals");
const reviewSelectionToolsEl = document.querySelector("#review-selection-tools");
const reviewSelectionCountEl = document.querySelector("#review-selection-count");
const reviewSelectAllEl = document.querySelector("#review-select-all");
const reviewSelectNoneEl = document.querySelector("#review-select-none");
const reviewSubmitStatusEl = document.querySelector("#review-submit-status");
const backupCreateEl = document.querySelector("#backup-create");
const backupSelectEl = document.querySelector("#backup-select");
const backupDownloadEl = document.querySelector("#backup-download");
const backupValidateEl = document.querySelector("#backup-validate");
const backupRestoreEl = document.querySelector("#backup-restore");
const backupStatusEl = document.querySelector("#backup-status");

function text(value) {
  return value === null || value === undefined || value === "" ? "-" : String(value);
}

function appendText(parent, tagName, value, className) {
  const child = document.createElement(tagName);
  if (className) child.className = className;
  child.textContent = text(value);
  parent.appendChild(child);
  return child;
}

function appendCell(row, value, className) {
  return appendText(row, "td", value, className);
}

function iterationLabel(value, reviewCaseStatus) {
  if (value === "processed") return "已迭代";
  if (value === "no_change_confirmed") return "已确认无需修改";
  if (reviewCaseStatus === "analyzed") return "待批准";
  if (reviewCaseStatus === "applying") return "正在应用";
  if (reviewCaseStatus === "failed") return "应用失败";
  if (reviewCaseStatus === "stale") return "需要重新分析";
  return "未迭代";
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    showAuthentication("验证已失效，请重新输入令牌");
  }
  if (!response.ok) {
    let detail = `${url} HTTP ${response.status}`;
    try {
      const error = await response.json();
      if (error.detail) detail = error.detail;
    } catch (_) {
      // Keep the HTTP fallback when the response is not JSON.
    }
    throw new Error(detail);
  }
  return response.json();
}

function showAuthentication(message = "请输入本地访问令牌") {
  authSectionEl.hidden = false;
  adminContentEl.hidden = true;
  logoutEl.hidden = true;
  authStatusEl.textContent = message;
  statusEl.textContent = "等待本地访问验证";
}

function showDashboard() {
  authSectionEl.hidden = true;
  adminContentEl.hidden = false;
  logoutEl.hidden = false;
}

async function loadDashboard() {
  try {
    const [reviewStatus, memorySystems, personaDocs, relationshipState, generationMetrics, speechMetrics, runtimeBackups] = await Promise.all([
      fetchJson(`/v1/admin/dialogue-iteration-status?user_id=${USER_ID}`),
      fetchJson(`/v1/memory-systems/${USER_ID}`),
      fetchJson("/v1/admin/persona-docs"),
      fetchJson(`/v1/relationship-state/${USER_ID}`),
      fetchJson("/v1/admin/generation-metrics?limit=100"),
      fetchJson("/v1/admin/speech-metrics?limit=100"),
      fetchJson("/v1/admin/runtime-backups"),
    ]);
    state.reviewStatus = reviewStatus;
    state.ordinaryMemories = memorySystems.ordinary_memories || [];
    state.relationshipMemories = memorySystems.relationship_memories || [];
    state.personaDocs = personaDocs.documents || [];
    state.relationshipState = relationshipState;
    state.generationMetrics = generationMetrics;
    state.speechMetrics = speechMetrics;
    state.runtimeBackups = runtimeBackups.backups || [];
    render();
    statusEl.textContent = "本地状态已加载";
  } catch (error) {
    statusEl.textContent = `读取失败：${error.message}`;
  }
}

function render() {
  document.querySelector("#summary-archives").textContent = state.reviewStatus.all.length;
  document.querySelector("#summary-dialogue").textContent = state.reviewStatus.pending_dialogue_iteration.length;
  document.querySelector("#summary-completed").textContent = state.reviewStatus.completed.length;
  document.querySelector("#summary-affinity").textContent = state.relationshipState.label;
  document.querySelector("#summary-affinity-detail").textContent =
    `亲近 ${state.relationshipState.affinity} · 信任 ${state.relationshipState.trust} · 稳定 ${state.relationshipState.stability}`;
  const metrics = state.generationMetrics || { outcomes: {}, routes: {}, sample_size: 0 };
  const firstToken = metrics.average_first_token_ms;
  document.querySelector("#summary-generation").textContent =
    firstToken === null || firstToken === undefined ? "-" : `${Math.round(firstToken)} ms`;
  const outcomes = metrics.outcomes || {};
  const routes = metrics.routes || {};
  document.querySelector("#summary-generation-detail").textContent =
    `样本 ${metrics.sample_size || 0} · 成功 ${outcomes.success || 0} · 回退 ${outcomes.fallback || 0} · 取消 ${outcomes.cancelled || 0} · 错误 ${outcomes.error || 0} · Responses ${routes.responses || 0} / Chat ${routes.chat || 0}`;
  const speechMetrics = state.speechMetrics || { outcomes: {}, sample_size: 0 };
  const firstAudio = speechMetrics.average_first_audio_ms;
  document.querySelector("#summary-speech").textContent =
    firstAudio === null || firstAudio === undefined ? "-" : `${Math.round(firstAudio)} ms`;
  const speechOutcomes = speechMetrics.outcomes || {};
  document.querySelector("#summary-speech-detail").textContent =
    `样本 ${speechMetrics.sample_size || 0} · P50 ${Math.round(speechMetrics.p50_first_audio_ms || 0)} ms · P95 ${Math.round(speechMetrics.p95_first_audio_ms || 0)} ms · 成功 ${speechOutcomes.success || 0} · 取消 ${speechOutcomes.cancelled || 0} · 错误 ${speechOutcomes.error || 0}`;
  renderSessions();
  renderReviewList();
  renderMemories();
  renderPersonaDocs();
  renderRuntimeBackups();
}

function reviewItems() {
  const group = reviewFilterEl.value;
  const items = group === "all" ? state.reviewStatus.all || [] : state.reviewStatus[group] || [];
  const query = reviewSearchEl.value.trim().toLowerCase();
  if (!query) return items;
  return items.filter((item) => [
    item.archive_name,
    item.session_id,
    item.ended_at_display,
    iterationLabel(item.dialogue_iteration, item.review_case_status),
  ].some((value) => String(value || "").toLowerCase().includes(query)));
}

function renderReviewList() {
  reviewArchiveListEl.innerHTML = "";
  const items = reviewItems();
  reviewListCountEl.textContent = `${items.length} 条`;
  if (!items.length) {
    appendText(reviewArchiveListEl, "p", "当前没有符合条件的归档。", "empty");
    return;
  }
  for (const item of items) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "archive-list-item";
    button.dataset.status = item.review_case_status || item.dialogue_iteration || "unregistered";
    if (state.selectedArchive?.session_id === item.session_id) {
      button.classList.add("active");
    }
    appendText(button, "strong", item.archive_name || item.session_id);
    appendText(button, "span", `${iterationLabel(item.dialogue_iteration, item.review_case_status)} · ${text(item.message_count)} 条`);
    appendText(button, "span", item.ended_at_display || item.ended_at);
    button.addEventListener("click", () => loadArchiveDetail(item.user_id || USER_ID, item.session_id));
    reviewArchiveListEl.appendChild(button);
  }
}

async function loadArchiveDetail(userId, sessionId) {
  reviewSubmitStatusEl.textContent = "";
  reviewTurnsEl.textContent = "正在读取归档...";
  try {
    const archive = await fetchJson(
      `/v1/admin/session-archive?user_id=${encodeURIComponent(userId)}&session_id=${encodeURIComponent(sessionId)}`,
    );
    state.selectedArchive = archive;
    state.reviewCase = null;
    await loadExistingReviewCase(userId, sessionId);
    renderReviewDetail();
    renderReviewList();
  } catch (error) {
    reviewTurnsEl.textContent = `读取归档失败：${error.message}`;
  }
}

async function loadExistingReviewCase(userId, sessionId) {
  try {
    state.reviewCase = await fetchJson(
      `/v1/admin/archive-review-case?user_id=${encodeURIComponent(userId)}&session_id=${encodeURIComponent(sessionId)}`,
    );
  } catch (error) {
    if (!error.message.includes("not found")) throw error;
  }
}

function renderReviewDetail() {
  const archive = state.selectedArchive;
  if (!archive) return;
  reviewKickerEl.textContent = `${text(archive.ended_at_display || archive.ended_at)} · ${text(archive.message_count)} 条消息`;
  reviewTitleEl.textContent = archive.session_id;
  reviewBadgeEl.textContent = iterationLabel(archive.dialogue_iteration, archive.review_case_status);
  reviewBadgeEl.dataset.status = archive.review_case_status || archive.dialogue_iteration || "unregistered";
  reviewTurnCountEl.textContent = `${archive.turns.length} 条`;
  reviewTurnsEl.innerHTML = "";
  if (!archive.turns.length) {
    appendText(reviewTurnsEl, "p", "这段归档没有可显示消息。", "empty");
    renderReviewCase();
    return;
  }
  for (const turn of archive.turns) {
    const item = document.createElement("article");
    item.className = `turn-item role-${turn.role}`;
    const meta = document.createElement("header");
    appendText(meta, "strong", roleLabel(turn.role));
    appendText(meta, "span", turn.created_at);
    item.appendChild(meta);
    appendText(item, "p", turn.content);
    reviewTurnsEl.appendChild(item);
  }
  renderReviewCase();
}

function resetReviewDetail() {
  reviewKickerEl.textContent = "未选择归档";
  reviewTitleEl.textContent = "选择一段归档开始审阅";
  reviewBadgeEl.textContent = "-";
  reviewBadgeEl.dataset.status = "empty";
  reviewTurnCountEl.textContent = "0 条";
  reviewTurnsEl.innerHTML = "";
  reviewSubmitStatusEl.textContent = "";
  state.reviewCase = null;
  renderReviewCase();
}

function actionTypeLabel(value) {
  const labels = {
    ordinary_memory_create: "新增普通记忆",
    ordinary_memory_supersede: "替代普通记忆",
    relationship_memory_create: "新增 RME 记忆",
    relationship_memory_supersede: "替代 RME 记忆",
    relationship_state_update: "更新关系状态",
    persona_rule_create: "新增动态人格规则",
    persona_rule_deactivate: "停用动态人格规则",
  };
  return labels[value] || value;
}

function actionTone(value) {
  if (value.startsWith("ordinary_memory")) return "ordinary";
  if (value.startsWith("relationship_memory")) return "relationship";
  if (value === "relationship_state_update") return "state";
  return "persona";
}

function payloadKeyLabel(value) {
  const labels = {
    kind: "类型",
    content: "内容",
    importance: "重要度",
    confidence: "置信度",
    emotion: "情绪",
    emotion_before: "此前情绪",
    emotion_after: "之后情绪",
    emotion_intensity: "情绪强度",
    entities: "实体",
    tags: "标签",
    chain_ids: "关系链",
    target_memory_id: "原记忆",
    target_rule_id: "原规则",
    affinity: "亲近",
    trust: "信任",
    stability: "稳定",
    stage: "阶段",
    replacement: "替代内容",
  };
  return labels[value] || value;
}

function payloadValue(value) {
  if (Array.isArray(value)) return value.join("、") || "-";
  if (value && typeof value === "object") return JSON.stringify(value, null, 2);
  return text(value);
}

function appendPayload(parent, payload) {
  const list = document.createElement("dl");
  list.className = "proposal-payload";
  for (const [key, value] of Object.entries(payload || {})) {
    appendText(list, "dt", payloadKeyLabel(key));
    appendText(list, "dd", payloadValue(value));
  }
  parent.appendChild(list);
}

function appendEditField(parent, label, value, className, rows = 2) {
  const field = document.createElement("label");
  field.className = `proposal-edit-field ${className}`;
  appendText(field, "span", label);
  const input = document.createElement(rows === 1 ? "input" : "textarea");
  if (rows !== 1) input.rows = rows;
  input.value = value;
  field.appendChild(input);
  parent.appendChild(field);
  return input;
}

function appendEditableAction(parent, action, completed) {
  const title = appendEditField(parent, "标题", action.title, "proposal-title-field", 1);
  const reason = appendEditField(parent, "判断理由", action.reason, "proposal-reason-field", 2);
  const evidence = appendEditField(
    parent,
    "证据（每行一条）",
    (action.evidence || []).join("\n"),
    "proposal-evidence-field",
    2,
  );
  const payload = appendEditField(
    parent,
    "应用数据（JSON）",
    JSON.stringify(action.payload || {}, null, 2),
    "proposal-payload-field",
    7,
  );
  for (const input of [title, reason, evidence, payload]) input.disabled = completed;
}

function renderReviewCase() {
  const reviewCase = state.reviewCase;
  reviewProposalsEl.innerHTML = "";
  reviewApplyEl.disabled = true;
  reviewSaveEl.disabled = true;
  reviewApplyEl.textContent = "批准并应用";
  reviewSelectionToolsEl.hidden = true;
  reviewSelectionCountEl.textContent = "已选择 0 / 0";
  reviewAnalyzeEl.textContent = "开始分析";
  reviewAnalyzeEl.disabled = false;
  reviewModelEl.textContent = reviewCase?.model || "与小景共用模型";
  reviewSummaryEl.value = reviewCase?.summary || "尚未分析。";
  reviewSummaryEl.classList.toggle("empty", !reviewCase);
  reviewSummaryEl.disabled = !reviewCase;
  if (!reviewCase) return;

  const completed = reviewCase.status === "applied";
  reviewAnalyzeEl.textContent = completed ? "已完成" : "重新分析";
  reviewAnalyzeEl.disabled = completed;
  for (const action of reviewCase.actions || []) {
    const item = document.createElement("article");
    item.className = "proposal-item";
    item.dataset.tone = actionTone(action.action_type);
    const header = document.createElement("span");
    header.className = "proposal-header";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = action.action_id;
    checkbox.checked = action.approved || !completed;
    checkbox.disabled = completed;
    header.appendChild(checkbox);
    appendText(header, "strong", action.title);
    appendText(header, "span", actionTypeLabel(action.action_type), "proposal-type");
    item.appendChild(header);
    appendEditableAction(item, action, completed);
    reviewProposalsEl.appendChild(item);
  }
  if (!(reviewCase.actions || []).length) {
    appendText(reviewProposalsEl, "p", "AI 判断本轮无需修改长期状态。", "empty");
  }
  reviewSelectionToolsEl.hidden = completed || !(reviewCase.actions || []).length;
  reviewApplyEl.disabled = completed;
  reviewSaveEl.disabled = completed;
  reviewSummaryEl.disabled = completed;
  updateSelectionState();
  if (completed) {
    reviewApplyEl.textContent = "已应用";
    reviewSubmitStatusEl.textContent = "本轮已应用";
  }
}

function reviewDraft() {
  const actionElements = [...reviewProposalsEl.querySelectorAll(".proposal-item")];
  return {
    user_id: state.selectedArchive.user_id,
    session_id: state.selectedArchive.session_id,
    summary: reviewSummaryEl.value.trim(),
    actions: actionElements.map((item, index) => {
      let payload;
      try {
        payload = JSON.parse(item.querySelector(".proposal-payload-field textarea").value);
      } catch (_) {
        throw new Error(`第 ${index + 1} 项的应用数据不是有效 JSON`);
      }
      return {
        action_id: item.querySelector('input[type="checkbox"]').value,
        title: item.querySelector(".proposal-title-field input").value.trim(),
        reason: item.querySelector(".proposal-reason-field textarea").value.trim(),
        evidence: item.querySelector(".proposal-evidence-field textarea").value
          .split("\n")
          .map((value) => value.trim())
          .filter(Boolean),
        payload,
      };
    }),
  };
}

async function saveReviewDraft() {
  if (!state.selectedArchive || !state.reviewCase) return;
  reviewSaveEl.disabled = true;
  reviewSubmitStatusEl.textContent = "正在保存修改...";
  state.reviewCase = await fetchJson("/v1/admin/archive-review-case", {
    method: "PUT",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(reviewDraft()),
  });
  reviewSubmitStatusEl.textContent = "修改已保存";
  reviewSaveEl.disabled = false;
}

function proposalCheckboxes() {
  return [...reviewProposalsEl.querySelectorAll('input[type="checkbox"]:not(:disabled)')];
}

function updateSelectionState() {
  const boxes = proposalCheckboxes();
  const selected = boxes.filter((item) => item.checked).length;
  reviewSelectionCountEl.textContent = `已选择 ${selected} / ${boxes.length}`;
  if (!state.reviewCase || state.reviewCase.status === "applied") return;
  if (!boxes.length) reviewApplyEl.textContent = "确认无需修改";
  else if (!selected) reviewApplyEl.textContent = "不采纳并完成";
  else reviewApplyEl.textContent = `批准并应用 ${selected} 项`;
}

function roleLabel(role) {
  if (role === "assistant") return "小景";
  if (role === "user") return "用户";
  return "系统";
}

function renderSessions() {
  const group = sessionFilterEl.value;
  const items = group === "all" ? state.reviewStatus.all : state.reviewStatus[group];
  sessionsBodyEl.innerHTML = "";
  for (const item of items || []) {
    const row = document.createElement("tr");
    appendCell(row, item.archive_name || item.archive_date || item.session_id);
    appendCell(row, item.ended_at_display || item.ended_at);
    appendCell(row, item.session_id);
    appendCell(row, item.message_count);
    appendCell(row, iterationLabel(item.dialogue_iteration, item.review_case_status));
    appendCell(row, item.affinity_events);
    appendCell(row, item.archive_path, "path-cell");
    sessionsBodyEl.appendChild(row);
  }
}

function renderMemoryList(target, memories, emptyText) {
  target.innerHTML = "";
  if (!memories.length) {
    appendText(target, "p", emptyText, "empty");
    return;
  }
  for (const memory of memories) {
    const item = document.createElement("article");
    item.className = "item-card";
    appendText(item, "div", `${text(memory.kind)} · ${text(memory.memory_id)}`, "item-meta");
    appendText(item, "p", memory.content);
    target.appendChild(item);
  }
}

function renderMemories() {
  renderMemoryList(ordinaryMemoriesListEl, state.ordinaryMemories, "暂无普通记忆。");
  renderMemoryList(relationshipMemoriesListEl, state.relationshipMemories, "暂无 RME 关系记忆。");
}

function renderPersonaDocs() {
  personaDocsEl.innerHTML = "";
  for (const doc of state.personaDocs) {
    const item = document.createElement("article");
    item.className = "doc-card";
    const header = document.createElement("header");
    appendText(header, "strong", doc.title);
    appendText(header, "span", doc.path);
    item.appendChild(header);
    appendText(item, "pre", doc.content);
    personaDocsEl.appendChild(item);
  }
}

document.querySelectorAll(".tabs button").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((item) => item.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.remove("active"));
    button.classList.add("active");
    document.querySelector(`#tab-${button.dataset.tab}`).classList.add("active");
  });
});

sessionFilterEl.addEventListener("change", renderSessions);
reviewFilterEl.addEventListener("change", () => {
  state.selectedArchive = null;
  resetReviewDetail();
  renderReviewList();
});
reviewSearchEl.addEventListener("input", renderReviewList);
reviewProposalsEl.addEventListener("change", updateSelectionState);
reviewSelectAllEl.addEventListener("click", () => {
  proposalCheckboxes().forEach((item) => { item.checked = true; });
  updateSelectionState();
});
reviewSelectNoneEl.addEventListener("click", () => {
  proposalCheckboxes().forEach((item) => { item.checked = false; });
  updateSelectionState();
});
backupSelectEl.addEventListener("change", renderRuntimeBackups);
backupCreateEl.addEventListener("click", async () => {
  backupCreateEl.disabled = true;
  backupStatusEl.textContent = "正在创建备份...";
  try {
    const result = await fetchJson("/v1/admin/runtime-backups", { method: "POST" });
    backupStatusEl.textContent = `备份已创建：${result.backup_name}（${result.file_count} 个文件）`;
    await loadDashboard();
  } catch (error) {
    backupStatusEl.textContent = `备份失败：${error.message}`;
  } finally {
    backupCreateEl.disabled = false;
  }
});
backupValidateEl.addEventListener("click", async () => {
  const name = selectedBackupName();
  if (!name) return;
  backupStatusEl.textContent = "正在校验备份...";
  try {
    const result = await fetchJson(`/v1/admin/runtime-backups/validate/${encodeURIComponent(name)}`);
    backupStatusEl.textContent = `校验通过：${result.manifest.file_count} 个文件，格式版本 ${result.manifest.schema_version}`;
  } catch (error) {
    backupStatusEl.textContent = `校验失败：${error.message}`;
  }
});
backupRestoreEl.addEventListener("click", async () => {
  const name = selectedBackupName();
  if (!name || !window.confirm(`确认恢复 ${name}？当前数据会先自动备份，恢复后需要重启服务。`)) return;
  backupRestoreEl.disabled = true;
  backupStatusEl.textContent = "正在校验并恢复...";
  try {
    const result = await fetchJson("/v1/admin/runtime-backups/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ backup_name: name, confirmed: true }),
    });
    backupStatusEl.textContent = `恢复完成；安全快照 ${result.safety_backup_name}。请重启服务后继续使用。`;
  } catch (error) {
    backupStatusEl.textContent = `恢复失败：${error.message}`;
    backupRestoreEl.disabled = false;
  }
});
reviewSaveEl.addEventListener("click", async () => {
  try {
    await saveReviewDraft();
  } catch (error) {
    reviewSubmitStatusEl.textContent = `保存失败：${error.message}`;
    reviewSaveEl.disabled = false;
  }
});

reviewAnalyzeEl.addEventListener("click", async () => {
  const archive = state.selectedArchive;
  if (!archive) {
    reviewSubmitStatusEl.textContent = "请先选择归档";
    return;
  }
  reviewAnalyzeEl.disabled = true;
  reviewSubmitStatusEl.textContent = "AI 正在分析...";
  try {
    state.reviewCase = await fetchJson("/v1/admin/archive-review/analyze", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        user_id: archive.user_id,
        session_id: archive.session_id,
      }),
    });
    archive.review_case_status = state.reviewCase.status;
    reviewSubmitStatusEl.textContent = "分析完成，请确认变更";
    renderReviewDetail();
    renderReviewList();
  } catch (error) {
    reviewSubmitStatusEl.textContent = `分析失败：${error.message}`;
  } finally {
    reviewAnalyzeEl.disabled = false;
  }
});

reviewApplyEl.addEventListener("click", async () => {
  const archive = state.selectedArchive;
  if (!archive || !state.reviewCase) return;
  const approvedActionIds = [...reviewProposalsEl.querySelectorAll('input[type="checkbox"]:checked')]
    .map((item) => item.value);
  reviewApplyEl.disabled = true;
  reviewSubmitStatusEl.textContent = "正在应用...";
  try {
    await saveReviewDraft();
    reviewSaveEl.disabled = true;
    reviewSubmitStatusEl.textContent = "正在应用...";
    state.reviewCase = await fetchJson("/v1/admin/archive-review/apply", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        user_id: archive.user_id,
        session_id: archive.session_id,
        approved_action_ids: approvedActionIds,
      }),
    });
    archive.review_case_status = state.reviewCase.status;
    reviewSubmitStatusEl.textContent = "已应用，下一轮聊天生效";
    renderReviewCase();
    await loadDashboard();
  } catch (error) {
    reviewSubmitStatusEl.textContent = `应用失败：${error.message}`;
    reviewApplyEl.disabled = false;
    reviewSaveEl.disabled = false;
  }
});

if (chatLinkEl) {
  chatLinkEl.addEventListener("click", (event) => {
    event.preventDefault();
    window.location.href = `/?launch=${new Date().toISOString().replace(/\D/g, "").slice(0, 14)}`;
  });
}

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
    showDashboard();
    await loadDashboard();
  } catch (error) {
    showAuthentication(`验证失败：${error.message}`);
  } finally {
    button.disabled = false;
  }
});

logoutEl.addEventListener("click", async () => {
  try {
    await fetchJson("/v1/auth/logout", {method: "POST"});
  } finally {
    showAuthentication("管理会话已退出");
  }
});

async function initializeAuthentication() {
  showAuthentication("正在验证本地会话...");
  try {
    const response = await fetch("/v1/auth/status");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.configured) {
      showAuthentication("未配置管理员令牌，请重新运行启动脚本");
      return;
    }
    if (!data.authenticated) {
      showAuthentication();
      return;
    }
    showDashboard();
    await loadDashboard();
  } catch (error) {
    showAuthentication(`验证服务不可用：${error.message}`);
  }
}

function selectedBackupName() {
  return backupSelectEl.value || "";
}

function renderRuntimeBackups() {
  const previous = selectedBackupName();
  backupSelectEl.replaceChildren();
  for (const backup of state.runtimeBackups) {
    const option = document.createElement("option");
    option.value = backup.backup_name;
    option.textContent = `${backup.created_at || "时间未知"} · ${backup.file_count ?? "?"} 个文件${backup.valid ? "" : " · 校验失败"}`;
    option.disabled = !backup.valid;
    backupSelectEl.appendChild(option);
  }
  if (previous && state.runtimeBackups.some((item) => item.backup_name === previous)) {
    backupSelectEl.value = previous;
  }
  const name = selectedBackupName();
  backupDownloadEl.href = name
    ? `/v1/admin/runtime-backups/download/${encodeURIComponent(name)}`
    : "#";
  backupDownloadEl.setAttribute("aria-disabled", name ? "false" : "true");
  backupValidateEl.disabled = !name;
  backupRestoreEl.disabled = !name;
  if (!state.runtimeBackups.length) backupStatusEl.textContent = "暂无备份。";
}

initializeAuthentication();
