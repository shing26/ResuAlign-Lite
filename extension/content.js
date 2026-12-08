/* ResuAlign 网申回填 content script：
 * 右下角悬浮按钮 → 侧边栏（Shadow DOM）→ 逐字段点击填充 / 跳下一个 / 一键全填。
 * 数据经 background 从本地 ResuAlign 服务拉取，全程不过第三方服务器。 */

let sidebarHost = null;
let entries = [];
let fillCore = null;
let loadState = "idle";
let currentResumeTitle = "";

async function loadCore() {
  const url = chrome.runtime.getURL("fill-core.js");
  return import(url);
}

/* 主简历列表：走 background 的新消息，侧栏据此渲染下拉；401 的鉴权文案
 * 由 background 统一给出，这里不重复判断状态码。 */
async function loadResumeList() {
  const config = await chrome.storage.local.get(["server", "token", "resumeId"]);
  const response = await chrome.runtime.sendMessage({
    type: "list-resumes",
    server: config.server || "http://127.0.0.1:8000",
    token: config.token || "",
    resumeId: config.resumeId || "",
  });
  if (!response || !response.ok) {
    throw new Error((response && response.error) || "主简历列表获取失败");
  }
  return {
    options: response.resumes || [],
    selectedResumeId: response.selectedResumeId || config.resumeId || "",
  };
}

async function loadProfiles() {
  const config = await chrome.storage.local.get(["server", "token", "resumeId"]);
  const response = await chrome.runtime.sendMessage({
    type: "fetch-profile",
    server: config.server || "http://127.0.0.1:8000",
    token: config.token || "",
    resumeId: config.resumeId || "",
  });
  if (!response || !response.ok) {
    throw new Error((response && response.error) || "档案获取失败");
  }
  const core = await loadCore();
  entries = response.profiles.flatMap((p) => core.flattenProfile(p.profile));
  currentResumeTitle = response.title || "";
  return { core, stale: response.profiles.some((p) => p.profile.stale) };
}

function buildSidebar() {
  if (sidebarHost) return;
  sidebarHost = document.createElement("div");
  sidebarHost.id = "ra-autofill-host";
  const shadow = sidebarHost.attachShadow({ mode: "open" });

  const style = document.createElement("style");
  style.textContent = `
    :host {
      color-scheme: light;
      --ra-surface: #fff;
      --ra-text: #0f172a;
      --ra-text-muted: #64748b;
      --ra-border: #e2e8f0;
      --ra-entry-surface: #f8fafc;
      --ra-entry-hover: #eef2ff;
      --ra-accent: #4f46e5;
      --ra-accent-fg: #fff;
      --ra-accent-text: #4f46e5;
      --ra-control-text: #000;
      --ra-status: #059669;
      --ra-error: #dc2626;
      --ra-shadow-fab: 0 4px 14px rgba(0,0,0,.25);
      --ra-shadow-panel: 0 10px 30px rgba(0,0,0,.18);
      --ra-warn: #b45309;
    }
    @media (prefers-color-scheme: dark) {
      :host {
        color-scheme: dark;
        --ra-surface: #1e293b;
        --ra-text: #f1f5f9;
        --ra-text-muted: #94a3b8;
        --ra-border: #334155;
        --ra-entry-surface: #0f172a;
        --ra-entry-hover: #1e1b4b;
        --ra-accent: #4f46e5;
        --ra-accent-fg: #fff;
        --ra-accent-text: #a5b4fc;
        --ra-control-text: #f1f5f9;
        --ra-status: #6ee7b7;
        --ra-error: #fca5a5;
        --ra-shadow-fab: 0 4px 14px rgba(0,0,0,.45);
        --ra-shadow-panel: 0 10px 30px rgba(0,0,0,.5);
        --ra-warn: #fbbf24;
      }
    }
    .ra-fab { position: fixed; right: 18px; bottom: 18px; z-index: 2147483600;
      width: 44px; height: 44px; border-radius: 50%; border: 0; cursor: pointer;
      background: var(--ra-accent); color: var(--ra-accent-fg); font-size: 12px; font-weight: 600;
      box-shadow: var(--ra-shadow-fab); }
    .ra-sidebar { position: fixed; right: 18px; bottom: 70px; z-index: 2147483600;
      display: flex; flex-direction: column; width: 280px; max-height: 60vh;
      overflow: hidden; background: var(--ra-surface);
      border: 1px solid var(--ra-border); border-radius: 12px; padding: 12px;
      box-shadow: var(--ra-shadow-panel); font: 13px/1.5 system-ui, sans-serif; color: var(--ra-text); }
    .ra-sidebar[hidden] { display: none; }
    .ra-sidebar > [data-ra="entries"] { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
    .ra-sidebar h3 { flex: 0 0 auto; margin: 0 0 6px; font-size: 14px; }
    .ra-tip { flex: 0 0 auto; margin: 0 0 8px; color: var(--ra-text-muted); font-size: 12px; }
    .ra-resume { flex: 0 0 auto; display: flex; align-items: center; gap: 6px;
      margin: 0 0 8px; font-size: 12px; color: var(--ra-text-muted); }
    .ra-resume[hidden] { display: none; }
    .ra-resume select { flex: 1 1 auto; min-width: 0; padding: 4px 6px;
      border: 1px solid var(--ra-border); border-radius: 6px;
      background: var(--ra-surface); color: var(--ra-control-text); font: inherit; }
    .ra-group { font-weight: 600; margin: 8px 0 4px; color: var(--ra-accent-text); font-size: 12px; }
    .ra-entry { display: flex; justify-content: space-between; gap: 6px; width: 100%;
      border: 1px solid var(--ra-border); background: var(--ra-entry-surface); border-radius: 6px;
      padding: 5px 8px; margin-bottom: 4px; cursor: pointer; text-align: left;
      font: inherit; color: var(--ra-control-text); }
    .ra-entry:hover { background: var(--ra-entry-hover); }
    .ra-entry .ra-label { font-weight: 500; }
    .ra-entry .ra-value { color: var(--ra-text-muted); max-width: 130px; overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; }
    .ra-actions { flex: 0 0 auto; display: flex; gap: 6px; margin-top: 8px; }
    .ra-actions button { flex: 1; padding: 6px; border: 1px solid var(--ra-border);
      border-radius: 6px; background: var(--ra-surface); cursor: pointer; font: inherit;
      color: var(--ra-control-text); }
    .ra-actions .ra-fill-all { background: var(--ra-accent); color: var(--ra-accent-fg); border-color: var(--ra-accent); }
    .ra-status { flex: 0 0 auto; margin-top: 6px; font-size: 12px; color: var(--ra-status); min-height: 16px; }
    .ra-warn { color: var(--ra-warn); }
    .ra-error { color: var(--ra-error); }
    .ra-actions button:disabled { opacity: .55; cursor: not-allowed; }
    .ra-retry { flex: 0 0 auto; align-self: flex-start; margin-top: 6px; padding: 4px 10px;
      border: 1px solid var(--ra-border); border-radius: 6px; background: var(--ra-surface);
      color: var(--ra-control-text); cursor: pointer; font: inherit; }
    .ra-retry[hidden] { display: none; }
    .ra-close { position: absolute; top: 6px; right: 8px; border: 0; background: none; cursor: pointer; font-size: 14px;
      color: var(--ra-control-text); }
  `;
  shadow.appendChild(style);

  const panel = document.createElement("div");
  panel.className = "ra-sidebar";
  panel.innerHTML = `
    <button class="ra-close" data-ra="close" title="收起">✕</button>
    <h3>ResuAlign 回填</h3>
    <p class="ra-tip">先点击网页上的输入框，再点下面的字段填入。</p>
    <label class="ra-resume" data-ra="resume-field" hidden>
      <span>主简历</span>
      <select data-ra="resume"></select>
    </label>
    <div data-ra="entries"></div>
    <div class="ra-actions">
      <button data-ra="next">跳下一个空框</button>
      <button data-ra="fill-all" class="ra-fill-all">一键全填（实验）</button>
    </div>
    <div class="ra-status" data-ra="status"></div>
    <button class="ra-retry" data-ra="retry" hidden>重试</button>
  `;
  shadow.appendChild(panel);

  const fab = document.createElement("button");
  fab.className = "ra-fab";
  fab.textContent = "回填";
  fab.addEventListener("click", () => {
    panel.hidden = !panel.hidden;
    if (!panel.hidden && loadState === "idle") startLoad();
  });
  shadow.appendChild(fab);
  panel.hidden = true;
  document.documentElement.appendChild(sidebarHost);

  shadow.querySelector('[data-ra="close"]').addEventListener("click", () => {
    panel.hidden = true;
  });

  shadow.querySelector('[data-ra="retry"]').addEventListener("click", () => {
    startLoad();
  });

  /* 切换主简历：由 background 持久化 resumeId 后重新拉取该份档案。 */
  shadow.querySelector('[data-ra="resume"]').addEventListener("change", async (event) => {
    const resumeId = event.target.value;
    if (!resumeId) return;
    const response = await chrome.runtime.sendMessage({
      type: "select-resume",
      resumeId,
    });
    if (!response || !response.ok) {
      setStatus("主简历选择未能保存，请重试", "error");
      return;
    }
    startLoad();
  });

  shadow.querySelector('[data-ra="next"]').addEventListener("click", () => {
    if (!fillCore) return;
    const next = fillCore.nextEmptyInput(document, document.activeElement);
    if (next) {
      next.focus();
      next.scrollIntoView({ block: "center" });
      setStatus("已定位到下一个空框");
    } else {
      setStatus("没有更多空输入框", "error");
    }
  });

  shadow.querySelector('[data-ra="fill-all"]').addEventListener("click", () => {
    if (!fillCore) return;
    const count = fillCore.fillAll(document, entries);
    setStatus(
      count ? `已填 ${count} 个字段（请逐项核对）` : "没有匹配到字段",
      count ? "" : "error",
    );
  });
}

/* 下拉选项：options 来自 background 的 list-resumes（已按更新时间降序）。 */
function renderResumeOptions(options, selectedResumeId) {
  const field = sidebarHost.shadowRoot.querySelector('[data-ra="resume-field"]');
  const select = sidebarHost.shadowRoot.querySelector('[data-ra="resume"]');
  select.innerHTML = "";
  for (const option of options) {
    const node = document.createElement("option");
    node.value = option.resumeId;
    node.textContent = option.title;
    select.appendChild(node);
  }
  if (selectedResumeId) select.value = selectedResumeId;
  field.hidden = options.length === 0;
}

/* 只填充既有面板的 entries 区；首次加载/重试都走这里，不销毁重建面板。 */
function renderEntries(core) {
  const mount = sidebarHost.shadowRoot.querySelector('[data-ra="entries"]');
  mount.innerHTML = "";
  let lastGroup = "";
  for (const entry of entries) {
    if (entry.group !== lastGroup) {
      lastGroup = entry.group;
      const head = document.createElement("div");
      head.className = "ra-group";
      head.textContent = entry.group;
      mount.appendChild(head);
    }
    const btn = document.createElement("button");
    btn.className = "ra-entry";
    btn.innerHTML = `<span class="ra-label">${escapeHtml(entry.label)}</span><span class="ra-value">${escapeHtml(entry.value)}</span>`;
    btn.addEventListener("click", () => {
      const target = document.activeElement && core.isFillable(document.activeElement)
        ? document.activeElement
        : core.nextEmptyInput(document, null);
      if (!target) {
        setStatus("页面上没有可填写的输入框", "error");
        return;
      }
      core.setNativeValue(target, entry.value);
      setStatus(`已填入：${entry.label}`);
    });
    mount.appendChild(btn);
  }
}

/* kind: ""（普通/成功）| "error" | "warn"（stale 等需注意但非失败的状态）。 */
function setStatus(text, kind = "") {
  const node = sidebarHost.shadowRoot.querySelector('[data-ra="status"]');
  node.textContent = text;
  node.className = `ra-status${kind === "error" ? " ra-error" : kind === "warn" ? " ra-warn" : ""}`;
}

function setActionsDisabled(disabled) {
  for (const button of sidebarHost.shadowRoot.querySelectorAll(".ra-actions button")) {
    button.disabled = disabled;
  }
}

function setRetryVisible(visible) {
  sidebarHost.shadowRoot.querySelector('[data-ra="retry"]').hidden = !visible;
}

function setResumeDisabled(disabled) {
  sidebarHost.shadowRoot.querySelector('[data-ra="resume"]').disabled = disabled;
}

function setBusy(busy) {
  const panel = sidebarHost.shadowRoot.querySelector(".ra-sidebar");
  if (!busy) {
    panel.removeAttribute("aria-busy");
    return;
  }
  panel.setAttribute("aria-busy", "true");
  sidebarHost.shadowRoot.querySelector('[data-ra="entries"]').innerHTML =
    '<p class="ra-tip">加载中…</p>';
}

async function startLoad() {
  if (loadState === "loading") return;
  loadState = "loading";
  const panel = sidebarHost.shadowRoot.querySelector(".ra-sidebar");
  panel.hidden = false;
  setBusy(true);
  setActionsDisabled(true);
  setResumeDisabled(true);
  setRetryVisible(false);
  setStatus("");
  try {
    const { options, selectedResumeId } = await loadResumeList();
    renderResumeOptions(options, selectedResumeId);
    const { core, stale } = await loadProfiles();
    fillCore = core;
    renderEntries(core);
    loadState = "ready";
    setBusy(false);
    setActionsDisabled(false);
    setResumeDisabled(false);
    const titleSuffix = currentResumeTitle
      ? ` · 当前简历：${currentResumeTitle}`
      : "";
    setStatus(
      stale
        ? `档案已过期（简历内容有改动），建议回简历中心重新生成${titleSuffix}`
        : `已加载 ${entries.length} 个字段${titleSuffix}`,
      stale ? "warn" : "",
    );
  } catch (error) {
    loadState = "error";
    setBusy(false);
    setActionsDisabled(true);
    // 列表已渲染时保留下拉，方便换一份简历重试。
    setResumeDisabled(false);
    sidebarHost.shadowRoot.querySelector('[data-ra="entries"]').innerHTML = "";
    setStatus(error.message || "档案获取失败", "error");
    setRetryVisible(true);
  }
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = String(text ?? "");
  return div.innerHTML;
}

async function toggle() {
  if (!sidebarHost) buildSidebar();
  const panel = sidebarHost.shadowRoot.querySelector(".ra-sidebar");
  panel.hidden = !panel.hidden;
  if (!panel.hidden && loadState === "idle") await startLoad();
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "toggle-sidebar") {
    toggle().then(() => sendResponse({ ok: true }));
    return true;
  }
  return false;
});
