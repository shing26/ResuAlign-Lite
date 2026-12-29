/* RA-INTAKE-1 · 页面捕获确认页。
 *
 * 油猴脚本 / 书签只负责把「标题 + URL + 可见正文」POST 到 /api/capture；本页读取暂存
 * 快照，让用户核对/修改/删除解析字段，确认后才创建岗位（source=capture）。
 * 低置信字段以琥珀色高亮；重复岗位只提示「打开已有 / 仍新建」，不自动合并。
 * 取消不会产生任何岗位。
 */
import { api, esc, toast } from "./events.js";
import { icon } from "./icons.js";

const LOW_CONFIDENCE = 0.6;

const SCALAR_FIELDS = [
  { key: "title", label: "岗位名称", placeholder: "例如：后端工程师" },
  { key: "company", label: "公司", placeholder: "公司名称" },
  { key: "location", label: "城市", placeholder: "例如：上海" },
  { key: "salary_text", label: "薪资（原文）", placeholder: "例如：20-30K·15薪" },
  { key: "education", label: "学历要求", placeholder: "例如：本科" },
  { key: "graduation", label: "届别 / 毕业信号", placeholder: "例如：2026届" },
];

const SIGNAL_GROUPS = [
  { key: "responsibilities", label: "职责", placeholder: "一条岗位职责" },
  { key: "requirements", label: "要求", placeholder: "一条任职要求" },
];

const view = {
  captureId: "",
  snapshot: null,
  force: false,
  dirty: false,
  busy: false,
};

function isLowConfidence(item) {
  if (!item || typeof item !== "object") return true;
  const confidence = Number(item.confidence);
  const hasEvidence = Boolean(String(item.evidence || "").trim());
  return !Number.isFinite(confidence) || confidence < LOW_CONFIDENCE || !hasEvidence;
}

function confidenceLabel(item) {
  const confidence = Number(item && item.confidence);
  if (!Number.isFinite(confidence)) return "未解析";
  return `置信 ${Math.round(confidence * 100)}%`;
}

function evidenceHtml(item) {
  const evidence = String((item && item.evidence) || "").trim();
  if (!evidence) {
    return `<span class="capture-evidence is-missing">${icon(
      "triangle-alert",
      12,
    )} 未找到逐字证据，请人工核对</span>`;
  }
  return `<span class="capture-evidence" title="原文逐字证据">${icon(
    "file-text",
    12,
  )} ${esc(evidence)}</span>`;
}

function scalarFieldHtml(name, label, placeholder, field) {
  const item = field && typeof field === "object" ? field : {};
  const low = isLowConfidence(item);
  return `<label class="capture-field${low ? " is-low" : ""}" data-capture-field="${esc(
    name,
  )}">
      <span class="capture-field__head">
        <span class="capture-field__label">${esc(label)}</span>
        <span class="capture-field__conf${low ? " is-low" : ""}">${esc(
          confidenceLabel(item),
        )}${low ? " · 低置信" : ""}</span>
      </span>
      <input type="text" name="${esc(name)}" value="${esc(
        item.value || "",
      )}" placeholder="${esc(placeholder)}" autocomplete="off">
      ${evidenceHtml(item)}
    </label>`;
}

function signalItemsHtml(groupKey, items) {
  const list = Array.isArray(items) ? items : [];
  return list
    .map((raw) => {
      const item = raw && typeof raw === "object" ? raw : { text: String(raw || "") };
      const low = isLowConfidence(item);
      return `<div class="capture-item${low ? " is-low" : ""}" data-capture-item>
        <div class="capture-item__row">
          <input type="text" name="${esc(groupKey)}" value="${esc(
            item.text || "",
          )}" aria-label="${esc(groupKey === "responsibilities" ? "职责" : "要求")}条目">
          <button type="button" class="btn btn-ghost btn-sm" data-capture-remove aria-label="删除该条">${icon(
            "x",
            13,
          )}</button>
        </div>
        ${evidenceHtml(item)}
      </div>`;
    })
    .join("");
}

function signalGroupHtml(group) {
  const items = view.snapshot && view.snapshot.fields ? view.snapshot.fields[group.key] : [];
  return `<div class="capture-signal-group" data-capture-group="${esc(group.key)}">
    <div class="capture-signal-head">
      <h4>${esc(group.label)}</h4>
      <button type="button" class="btn btn-outline btn-sm" data-capture-add="${esc(
        group.key,
      )}">${icon("plus", 16)} 添加一条</button>
    </div>
    <div data-capture-items>${signalItemsHtml(group.key, items)}</div>
  </div>`;
}

function duplicatesHtml(duplicates) {
  if (!Array.isArray(duplicates) || !duplicates.length) return "";
  return `<section class="capture-banner capture-banner--warn" data-capture-duplicates role="status">
    <div class="capture-banner__title">${icon(
      "triangle-alert",
      16,
    )} 发现 ${duplicates.length} 个疑似重复岗位</div>
    <p class="small muted">同 URL 或同公司+岗位名只提示去重，不会自动合并或覆盖已有岗位。</p>
    <ul class="capture-dup-list">
      ${duplicates
        .map(
          (item) => `<li data-capture-dup="${esc(item.job_id || "")}">
        <span class="capture-dup-list__job">
          <b>${esc(item.title || "未命名岗位")}</b>
          <span>${esc(item.company || "未知公司")} · ${esc(item.location || "城市未填")}</span>
          <span class="badge badge-amber">${esc(
            item.matched === "url" ? "同 URL" : "同公司+岗位名",
          )}</span>
        </span>
        <span class="capture-dup-list__actions">
          <a class="btn btn-secondary btn-sm" href="#/jobs?job=${encodeURIComponent(
            item.job_id || "",
          )}">打开已有</a>
          <button type="button" class="btn btn-ghost btn-sm" data-capture-force>仍新建</button>
        </span>
      </li>`,
        )
        .join("")}
    </ul>
  </section>`;
}

function llmBannerHtml(snapshot) {
  if (!snapshot) return "";
  if (snapshot.llm_status === "pending") {
    return `<div class="capture-banner capture-banner--info" data-capture-llm role="status">
      <span class="capture-spinner" aria-hidden="true"></span>
      正在用 AI 解析公司 / 岗位 / 城市 / 职责 / 要求 / 学历届别（最多 1 次调用，同原文走缓存）…
    </div>`;
  }
  if (snapshot.llm_status === "ok") {
    return `<div class="capture-banner capture-banner--ok" data-capture-llm role="status">${icon(
      "check",
      16,
    )} AI 已解析；低置信字段已高亮，请核对后确认入库。原文快照会随岗位保留。</div>`;
  }
  const reason = snapshot.llm_error ? `（${snapshot.llm_error}）` : "";
  return `<div class="capture-banner capture-banner--warn" data-capture-llm role="status">${icon(
    "triangle-alert",
    16,
  )} AI 解析不可用${esc(reason)}，已降级为手填：可直接修改下方字段后入库。
    <button type="button" class="btn btn-ghost btn-sm" data-capture-reanalyze>重新解析</button>
  </div>`;
}

function safeUrl(url) {
  const value = String(url || "").trim();
  return /^https?:\/\//i.test(value) ? value : "";
}

function confirmLabel() {
  return view.force ? "仍新建并入库" : "确认入库";
}

function captureFormHtml() {
  const snapshot = view.snapshot;
  const fields = snapshot.fields && typeof snapshot.fields === "object" ? snapshot.fields : {};
  const url = safeUrl(snapshot.url);
  const rawText = String(snapshot.raw_text || "");
  return `<div class="capture-view" data-capture-view data-capture-id="${esc(
    snapshot.capture_id,
  )}">
    <header class="capture-head">
      <div>
        <p class="capture-kicker">${icon("briefcase", 16)} 页面捕获 · 确认后才会入库</p>
        <h2>确认捕获的岗位</h2>
        <p class="capture-meta small muted">
          ${
            url
              ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(
                  url,
                )} ${icon("external-link", 12)}</a>`
              : "未提供来源 URL"
          }
          <span>· 原文 ${rawText.length} 字</span>
          ${
            snapshot.page_title
              ? `<span>· 页面标题：${esc(snapshot.page_title)}</span>`
              : ""
          }
        </p>
      </div>
      <span class="badge ${
        snapshot.llm_status === "ok"
          ? "badge-green"
          : snapshot.llm_status === "pending"
            ? "badge-blue"
            : "badge-amber"
      }">${
        snapshot.llm_status === "ok"
          ? "AI 已解析"
          : snapshot.llm_status === "pending"
            ? "解析中"
            : "手填降级"
      }</span>
    </header>

    ${llmBannerHtml(snapshot)}
    <div data-capture-duplicates-slot>${duplicatesHtml(snapshot.duplicates)}</div>

    <form class="capture-form" data-form="capture-confirm" novalidate>
      <section class="panel capture-panel">
        <div class="panel-head">
          <div>
            <h3>字段核对</h3>
            <p class="small muted">琥珀色 = 低置信 / 缺少逐字证据；所有字段可改可删，留空即不写入。</p>
          </div>
        </div>
        <div class="capture-grid">
          ${SCALAR_FIELDS.map((field) =>
            scalarFieldHtml(
              field.key,
              field.label,
              field.placeholder,
              fields[field.key],
            ),
          ).join("")}
        </div>
      </section>

      <section class="panel capture-panel">
        <div class="panel-head">
          <div>
            <h3>职责与要求信号</h3>
            <p class="small muted">仅作核对辅助，随快照保存并在岗位详情回看；不影响现有对齐/策略。</p>
          </div>
        </div>
        <div class="capture-signals">
          ${SIGNAL_GROUPS.map(signalGroupHtml).join("")}
        </div>
      </section>

      <section class="panel capture-panel">
        <div class="panel-head">
          <div>
            <h3>原文快照（JD 正文）</h3>
            <p class="small muted">确认后作为岗位 JD 入库，并保留未编辑的原始快照。</p>
          </div>
          <span class="small muted">${rawText.length} 字</span>
        </div>
        <textarea class="capture-raw" name="jd_text" rows="10" aria-label="JD 正文">${esc(
          rawText,
        )}</textarea>
      </section>

      <div class="capture-actions">
        <button class="btn btn-primary" type="submit" data-capture-confirm>${
          view.force ? "仍新建并入库" : "确认入库"
        }</button>
        <button class="btn btn-ghost" type="button" data-capture-cancel>取消（不创建岗位）</button>
        <span class="small muted">取消不会产生半成品；确认后才建立岗位（来源：页面捕获）。</span>
      </div>
    </form>
  </div>`;
}

function successHtml(result) {
  const title = String(
    (result.job && result.job.title) || result.title || "岗位",
  );
  return `<div class="capture-view" data-capture-done="created">
    <section class="panel capture-done">
      <span class="capture-done__icon">${icon("check", 24)}</span>
      <h2>已入库</h2>
      <p>岗位「${esc(title)}」已加入职位库，来源标记为「页面捕获」，原文快照已随岗位保留。</p>
      <div class="capture-actions">
        <a class="btn btn-primary" href="#/jobs?job=${encodeURIComponent(
          result.job_id || "",
        )}">查看岗位详情</a>
        <a class="btn btn-outline" href="#/jobs">返回职位库</a>
      </div>
    </section>
  </div>`;
}

function canceledHtml() {
  return `<div class="capture-view" data-capture-done="canceled">
    <section class="panel capture-done">
      <span class="capture-done__icon">${icon("x", 24)}</span>
      <h2>已取消捕获</h2>
      <p>没有创建任何岗位，也没有留下半成品。需要时可在原页面重新用油猴脚本或书签捕获。</p>
      <div class="capture-actions">
        <a class="btn btn-primary" href="#/jobs">返回职位库</a>
      </div>
    </section>
  </div>`;
}

function errorHtml(message) {
  return `<div class="capture-view" data-capture-error>
    <section class="panel capture-done">
      <span class="capture-done__icon">${icon("triangle-alert", 24)}</span>
      <h2>无法加载捕获快照</h2>
      <p role="alert">${esc(message || "请检查本地服务后重试。")}</p>
      <div class="capture-actions">
        <button class="btn btn-primary" type="button" data-capture-retry>重试</button>
        <a class="btn btn-ghost" href="#/jobs">返回职位库</a>
      </div>
    </section>
  </div>`;
}

function bindCaptureEvents(app) {
  if (app.dataset.captureBound === "1") return;
  app.dataset.captureBound = "1";

  app.addEventListener("click", async (event) => {
    const target = event.target.closest("button, a");
    if (!target || !app.contains(target)) return;
    if (target.matches("[data-capture-remove]")) {
      const row = target.closest("[data-capture-item]");
      if (row) row.remove();
      view.dirty = true;
      return;
    }
    if (target.matches("[data-capture-add]")) {
      const groupKey = target.dataset.captureAdd;
      const group = target.closest("[data-capture-group]");
      const items = group && group.querySelector("[data-capture-items]");
      if (!items) return;
      items.insertAdjacentHTML(
        "beforeend",
        `<div class="capture-item is-low" data-capture-item>
          <div class="capture-item__row">
            <input type="text" name="${esc(groupKey)}" value="" aria-label="新条目">
            <button type="button" class="btn btn-ghost btn-sm" data-capture-remove aria-label="删除该条">${icon(
              "x",
              13,
            )}</button>
          </div>
          <span class="capture-evidence is-missing">${icon(
            "triangle-alert",
            12,
          )} 手动新增，无原文证据</span>
        </div>`,
      );
      const input = items.querySelector("[data-capture-item]:last-child input");
      if (input) input.focus();
      view.dirty = true;
      return;
    }
    if (target.matches("[data-capture-force]")) {
      view.force = true;
      const confirm = app.querySelector("[data-capture-confirm]");
      if (confirm) confirm.textContent = confirmLabel();
      app.querySelectorAll("[data-capture-force]").forEach((button) => {
        button.disabled = true;
        button.textContent = "已选择仍新建";
      });
      toast("将忽略重复提示，按当前字段新建一条岗位", "info");
      return;
    }
    if (target.matches("[data-capture-reanalyze]")) {
      void runAnalyze(app);
      return;
    }
    if (target.matches("[data-capture-cancel]")) {
      await cancelCapture(app);
      return;
    }
    if (target.matches("[data-capture-retry]")) {
      await loadCapture(app, view.captureId);
    }
  });

  app.addEventListener("input", (event) => {
    if (event.target.closest("[data-form='capture-confirm']")) {
      view.dirty = true;
    }
  });

  app.addEventListener("submit", async (event) => {
    const form = event.target.closest("[data-form='capture-confirm']");
    if (!form) return;
    event.preventDefault();
    await submitConfirm(app, form);
  });
}

function paint(app) {
  app.innerHTML = captureFormHtml();
  bindCaptureEvents(app);
}

function injectDuplicateBanner(app, candidates) {
  const slot = app.querySelector("[data-capture-duplicates-slot]");
  if (!slot || !Array.isArray(candidates) || !candidates.length) return;
  slot.innerHTML = duplicatesHtml(candidates);
}

async function runAnalyze(app) {
  if (view.busy) return;
  view.busy = true;
  const banner = app.querySelector("[data-capture-llm]");
  if (banner) {
    banner.className = "capture-banner capture-banner--info";
    banner.innerHTML = `<span class="capture-spinner" aria-hidden="true"></span> 正在解析页面字段（最多 1 次 LLM 调用，同原文走缓存）…`;
  }
  try {
    const next = await api(
      `/api/capture/${encodeURIComponent(view.captureId)}/analyze`,
      { method: "POST" },
    );
    view.snapshot = next;
    if (view.dirty) {
      // 用户已经开始编辑：不重绘表单，只更新解析提示与低置信状态说明。
      const currentBanner = app.querySelector("[data-capture-llm]");
      if (currentBanner) {
        currentBanner.outerHTML = llmBannerHtml(next);
      }
      return;
    }
    paint(app);
  } catch (error) {
    toast(error.message || "解析失败，可继续手填后入库", "error");
    const currentBanner = app.querySelector("[data-capture-llm]");
    if (currentBanner) {
      currentBanner.className = "capture-banner capture-banner--warn";
      currentBanner.innerHTML = `${icon(
        "triangle-alert",
        16,
      )} 解析请求失败：${esc(
        error.message || "请稍后重试",
      )}。可直接手填后入库。 <button type="button" class="btn btn-ghost btn-sm" data-capture-reanalyze>重新解析</button>`;
    }
  } finally {
    view.busy = false;
  }
}

function collectSignals(form) {
  const values = (name) =>
    Array.from(form.querySelectorAll(`input[name="${name}"]`))
      .map((input) => String(input.value || "").trim())
      .filter(Boolean);
  return {
    responsibilities: values("responsibilities"),
    requirements: values("requirements"),
  };
}

async function submitConfirm(app, form) {
  const data = new FormData(form);
  const value = (name) => String(data.get(name) || "").trim();
  const numberOrNull = (name) => {
    const raw = value(name);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  };
  const title = value("title");
  if (!title) {
    toast("请先填写岗位名称", "error");
    const input = form.querySelector("input[name='title']");
    if (input) input.focus();
    return;
  }
  const jdText = String(data.get("jd_text") || "").trim();
  if (!jdText) {
    toast("JD 正文不能为空", "error");
    return;
  }
  const payload = {
    title,
    company: value("company"),
    location: value("location"),
    salary_text: value("salary_text"),
    education: value("education"),
    graduation: value("graduation"),
    salary_min: numberOrNull("salary_min"),
    salary_max: numberOrNull("salary_max"),
    jd_text: jdText,
    signals: collectSignals(form),
    force: view.force,
  };
  const button = form.querySelector("[data-capture-confirm]");
  if (button) {
    button.disabled = true;
    button.textContent = "正在入库…";
  }
  try {
    const result = await api(
      `/api/capture/${encodeURIComponent(view.captureId)}/confirm`,
      { method: "POST", body: JSON.stringify(payload) },
    );
    app.innerHTML = successHtml(result);
    toast("已创建岗位（来源：页面捕获）", "success");
  } catch (error) {
    if (button) {
      button.disabled = false;
      button.textContent = confirmLabel();
    }
    const detail = error && error.data ? error.data : null;
    if (error && error.status === 409 && detail && Array.isArray(detail.candidates)) {
      injectDuplicateBanner(app, detail.candidates);
      toast("发现疑似重复岗位：可打开已有，或点「仍新建」", "error");
      return;
    }
    toast(error.message || "入库失败，请重试", "error");
  }
}

async function cancelCapture(app) {
  if (!window.confirm("确定取消本次捕获？不会创建任何岗位。")) return;
  try {
    await api(`/api/capture/${encodeURIComponent(view.captureId)}/cancel`, {
      method: "POST",
    });
    app.innerHTML = canceledHtml();
    toast("已取消捕获，未创建岗位", "info");
  } catch (error) {
    toast(error.message || "取消失败，请重试", "error");
  }
}

async function loadCapture(app, captureId) {
  view.captureId = captureId;
  view.force = false;
  view.dirty = false;
  view.busy = false;
  view.snapshot = null;
  app.innerHTML = `<div class="capture-view" data-capture-loading>
    <section class="panel capture-done">
      <span class="skeleton is-shimmer capture-loading__bar"></span>
      <span class="skeleton is-shimmer capture-loading__bar"></span>
      <p class="small muted">正在读取捕获快照…</p>
    </section>
  </div>`;
  bindCaptureEvents(app);
  let snapshot;
  try {
    snapshot = await api(`/api/capture/${encodeURIComponent(captureId)}`);
  } catch (error) {
    app.innerHTML = errorHtml(error.message || "捕获快照不存在或无权访问");
    return;
  }
  view.snapshot = snapshot;
  if (snapshot.status === "canceled") {
    app.innerHTML = canceledHtml();
    return;
  }
  if (snapshot.status === "confirmed" && snapshot.job_id) {
    app.innerHTML = successHtml({
      job_id: snapshot.job_id,
      job: { title: (snapshot.confirmed && snapshot.confirmed.title) || snapshot.page_title },
    });
    return;
  }
  paint(app);
  if (snapshot.llm_status === "pending") {
    void runAnalyze(app);
  }
}

export async function renderCaptureView(app, captureId) {
  if (!captureId) {
    app.innerHTML = errorHtml("缺少捕获编号");
    return;
  }
  await loadCapture(app, captureId);
}
