import { api, closeModal, showModal, state, toast } from "./events.js";
import { esc, formatDate } from "./format.js";

const STATE_META = {
  current: ["已同步", "badge-green"],
  stale: ["有更新", "badge-amber"],
  needs_review: ["待确认", "badge-red"],
  source_missing: ["来源缺失", "badge-gray"],
  error: ["同步失败", "badge-red"],
};

const SYNC_MODE_LABEL = {
  auto: "自动同步",
  manual: "手动同步",
  paused: "已暂停",
};

const STRATEGY_PRESETS = [
  { key: "max_three_projects", label: "每版最多 3 个项目" },
  { key: "dual_three_project", label: "双三项目策略" },
  { key: "reorder_keeps_content", label: "重排不改写内容" },
  { key: "order_is_narrative", label: "顺序即叙事" },
];

function text(value) {
  return String(value == null ? "" : value).trim();
}

function safeList(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

function badgeFor(variant) {
  const [label, tone] = STATE_META[variant.sync_state] || ["未同步", "badge-gray"];
  return `<span class="badge ${tone}" data-variant-sync-state="${esc(variant.sync_state || "unknown")}">${esc(label)}</span>`;
}

function rulesHtml(variant) {
  const rules = safeList(variant.project_rules)
    .map((rule) => text(rule && rule.text ? rule.text : rule))
    .filter(Boolean)
    .slice(0, 3);
  if (!rules.length) {
    return '<p class="small muted">未填写项目要点（最多 3 条）</p>';
  }
  return `<ol class="graft-version-card__rules">${rules.map((rule) => `<li>${esc(rule)}</li>`).join("")}</ol>`;
}

function selectedProjectsHtml(variant) {
  const projects = safeList(variant && variant.selected_projects);
  if (!projects.length) {
    return '<p class="small muted" data-variant-project-list>继承来源主简历的全部项目</p>';
  }
  return `<ul class="small" data-variant-project-list>${projects
    .map((item) => `<li>${esc(text(item.title) || text(item.project_key) || "未命名项目")}</li>`)
    .join("")}</ul>`;
}

function variantCardHtml(direction, variant, index, total) {
  const hasVariant = Boolean(variant);
  const source = variant && variant.source;
  const sourceLabel = source
    ? `${text(source.title) || "来源主简历"} · v${esc(source.current_version ?? "—")}`
    : variant && variant.source_resume_id
      ? "来源主简历已不存在"
      : "尚未绑定来源";
  const selected = safeList(variant && variant.selected_projects).length;
  const actions = hasVariant
    ? `
      <button class="btn btn-outline btn-sm" type="button" data-action="resume-library-variant-edit" data-id="${esc(variant.resume_id)}">编辑配置</button>
      ${variant.source_resume_id ? `<button class="btn btn-outline btn-sm" type="button" data-action="resume-library-variant-sync" data-id="${esc(variant.resume_id)}">立即同步</button>` : ""}
      <button class="btn btn-ghost btn-sm" type="button" data-action="open-resume-archive" data-id="${esc(variant.resume_id)}" data-resume-history="1">查看内容与历史</button>
      <button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-variant-rebind" data-id="${esc(variant.resume_id)}">更换来源</button>
      ${variant.source_resume_id ? `<button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-variant-detach" data-id="${esc(variant.resume_id)}">解除来源</button>` : ""}
      <button class="btn btn-danger btn-sm" type="button" data-action="resume-library-variant-archive" data-id="${esc(variant.resume_id)}">归档</button>`
    : `<button class="btn btn-primary btn-sm" type="button" data-action="resume-library-variant-create" data-direction-id="${esc(direction.direction_id)}">创建方向版本</button>`;
  const staleHint = hasVariant && variant.sync_state !== "current"
    ? `<p class="small muted" data-variant-warning>${esc(variant.sync_error || "来源或项目选择需要确认后才能更新。")}</p>`
    : "";
  return `<article class="graft-version-card${hasVariant ? "" : " is-skeleton"}" data-resume-direction="${esc(direction.direction_id)}"${hasVariant ? ` data-resume-variant="${esc(variant.resume_id)}"` : ""}>
    <div class="graft-version-card__head">
      <strong>${esc(direction.name)}</strong>
      ${hasVariant ? badgeFor(variant) : '<span class="badge badge-gray">未创建</span>'}
    </div>
    <p class="small muted">${esc(direction.description || "自定义岗位方向")}</p>
    <div class="graft-version-card__meta row">
      <button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-direction-up" data-id="${esc(direction.direction_id)}" ${index === 0 ? "disabled" : ""} aria-label="上移方向">↑</button>
      <button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-direction-down" data-id="${esc(direction.direction_id)}" ${index === total - 1 ? "disabled" : ""} aria-label="下移方向">↓</button>
      <button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-direction-edit" data-id="${esc(direction.direction_id)}">改名</button>
      <button class="btn btn-ghost btn-sm" type="button" data-action="resume-library-direction-archive" data-id="${esc(direction.direction_id)}">归档方向</button>
    </div>
    ${hasVariant ? `
      <div class="graft-version-card__meta">
        <span class="small muted">${esc(variant.name)}</span>
        <span class="small muted">v${esc(variant.current_version || 1)} · ${esc(sourceLabel)}</span>
        <span class="small muted">${selected ? `选择 ${selected} 个项目` : "继承全部项目"} · ${esc(SYNC_MODE_LABEL[variant.sync_mode] || variant.sync_mode)}</span>
      </div>
      ${selectedProjectsHtml(variant)}
      ${rulesHtml(variant)}
      ${staleHint}
      <div class="graft-version-card__actions row">${actions}</div>`
      : `<p class="small muted">这是一份源主简历的可同步投影；配置只作组织，不改写事实。</p><div class="graft-version-card__actions row">${actions}</div>`}
  </article>`;
}

export function resumeLibrarySectionHtml(
  directions = [],
  variants = [],
  resumes = [],
  error = "",
) {
  const variantByDirection = new Map(
    safeList(variants).map((variant) => [variant.direction_id, variant]),
  );
  const ordered = safeList(directions).sort(
    (left, right) => Number(left.sort_order) - Number(right.sort_order),
  );
  const cards = ordered
    .map((direction, index) =>
      variantCardHtml(
        direction,
        variantByDirection.get(direction.direction_id),
        index,
        ordered.length,
      ),
    )
    .join("");
  const controls = `
    <div class="row">
      <button class="btn btn-outline btn-sm" type="button" data-action="resume-library-templates">使用推荐模板</button>
      <button class="btn btn-primary btn-sm" type="button" data-action="resume-library-direction-create">新增岗位方向</button>
    </div>`;
  const empty = `
    <div class="empty-state" data-resume-library-empty>
      <strong>还没有岗位方向</strong>
      <p class="small muted">可以从推荐模板开始，也可以创建只属于自己的方向。模板不会自动写入。</p>
      <div class="row">
        <button class="btn btn-primary btn-sm" type="button" data-action="resume-library-direction-create">自定义方向</button>
        <button class="btn btn-outline btn-sm" type="button" data-action="resume-library-templates">查看模板</button>
        ${safeList(resumes).length ? "" : '<button class="btn btn-ghost btn-sm" type="button" data-action="new-resume">先创建主简历</button>'}
      </div>
    </div>`;
  return `<section class="graft-version-library" data-graft-version-library data-resume-library aria-label="方向版本">
    <div class="graft-version-library__head">
      <div class="row"><div><h3>方向版本</h3><p>岗位方向由你定义；方向版本显式绑定一份主简历，项目与偏好不重复手填。</p></div></div>
      ${controls}
    </div>
    ${error ? `<p class="small muted" data-resume-library-error>${esc(error)}</p>` : ""}
    ${ordered.length ? `<div class="graft-version-library__grid">${cards}</div>` : empty}
    <div class="graft-version-rules-bar" data-graft-version-rules>
      <span>每版默认最多 3 个项目（可按版本关闭） · 项目要点最多 3 条 · 同步只在本地复制与排序原文，不调用模型</span>
      <span class="badge badge-gray">${ordered.length} 个方向 · ${safeList(variants).length} 个方向版本</span>
    </div>
  </section>`;
}

export async function loadResumeLibraryState() {
  try {
    const [directionPayload, variantPayload, catalogPayload] = await Promise.all([
      api("/api/resume-directions"),
      api("/api/resume-variants"),
      api("/api/resume-directions/catalog"),
    ]);
    state.resumeDirections = safeList(directionPayload.directions);
    state.resumeVariants = safeList(variantPayload.variants);
    state.resumeDirectionCatalog = {
      vocabulary: safeList(catalogPayload.vocabulary),
      templates: safeList(catalogPayload.templates),
      directions: safeList(catalogPayload.directions),
    };
    return { directions: state.resumeDirections, variants: state.resumeVariants, error: "" };
  } catch (error) {
    state.resumeDirections = [];
    state.resumeVariants = [];
    state.resumeDirectionCatalog = { vocabulary: [], templates: [], directions: [] };
    return {
      directions: [],
      variants: [],
      error: error.message || "方向版本加载失败，请刷新重试。",
    };
  }
}

function optionsHtml(items, selected = "", emptyLabel = "请选择") {
  const rows = [`<option value="">${esc(emptyLabel)}</option>`];
  safeList(items).forEach((item) => {
    rows.push(
      `<option value="${esc(item.value)}"${String(item.value) === String(selected) ? " selected" : ""}>${esc(item.label)}</option>`,
    );
  });
  return rows.join("");
}

async function projectsForSource(sourceId) {
  if (!sourceId) return [];
  const payload = await api(
    `/api/master-resumes/${encodeURIComponent(sourceId)}/projects`,
  );
  return safeList(payload.projects);
}

export function projectPickerHtml(projects, selectedKeys = []) {
  const selected = safeList(selectedKeys).map(text).filter(Boolean);
  const rows = safeList(projects).map((project) => {
    const key = text(project.project_key);
    const order = selected.indexOf(key);
    const checked = order >= 0;
    return `<label class="row" data-resume-library-project-row>
      <input type="checkbox" data-resume-library-project value="${esc(key)}"${checked ? " checked" : ""}>
      <span>${esc(text(project.title) || "未命名项目")} · ${esc(text(project.section) || "项目")}</span>
      <input type="number" min="1" data-resume-library-project-order value="${checked ? order + 1 : ""}" aria-label="项目顺序">
    </label>`;
  }).join("");
  return rows || '<p class="small muted">没有可选择的解析项目，将继承全部项目。</p>';
}

export function presetCheckboxesHtml(presets = {}) {
  return STRATEGY_PRESETS.map((preset) => {
    const enabled = !presets || presets[preset.key] !== false;
    return `<label class="row"><input type="checkbox" data-resume-library-preset="${esc(preset.key)}"${enabled ? " checked" : ""}>${esc(preset.label)}</label>`;
  }).join("");
}

async function openVariantEditor(directionId, variant = null, forceSource = false) {
  const directions = safeList(state.resumeDirections);
  const resumes = safeList(state.resumes);
  if (!resumes.length) {
    toast("请先创建或上传一份主简历，再创建方向版本。", "info");
    return;
  }
  const detail = variant
    ? await api(`/api/resume-variants/${encodeURIComponent(variant.resume_id)}`)
    : null;
  const selectedRecords = safeList(detail && detail.selected_projects);
  const selectedKeys = selectedRecords.map((item) => text(item.project_key));
  const defaultSource = detail ? text(detail.source_resume_id) : "";
  let projects = detail && Array.isArray(detail.available_projects)
    ? detail.available_projects
    : [];
  const knownKeys = new Set(projects.map((project) => text(project.project_key)));
  const missingSelected = selectedRecords
    .filter((record) => {
      const key = text(record.project_key);
      return key && !knownKeys.has(key);
    })
    .map((record) => ({
      project_key: text(record.project_key),
      title: `${text(record.title) || "已失效项目"}（来源中已不存在，请重新选择）`,
      section: text(record.section),
    }));
  const projectOptions = [...missingSelected, ...projects];
  const rules = safeList(detail && detail.project_rules);
  const directionOptions = directions.map((item) => ({
    value: item.direction_id,
    label: item.name,
  }));
  const resumeOptions = resumes.map((item) => ({
    value: item.resume_id,
    label: `${item.title} · v${item.current_version || 1}`,
  }));
  const activeDirection = directionId || text(detail && detail.direction_id);
  const requiresSource =
    forceSource || !detail || Boolean(detail && detail.source_resume_id);
  showModal(
    detail ? "编辑方向版本配置" : "创建方向版本",
    `<form data-form="resume-library-variant">
      <input type="hidden" name="variant_id" value="${esc(detail ? detail.resume_id : "")}">
      <input type="hidden" name="original_source_resume_id" value="${esc(detail ? detail.source_resume_id || "" : "")}">
      <input type="hidden" name="original_selected_keys" value="${esc(selectedKeys.join(","))}">
      <input type="hidden" name="require_source" value="${requiresSource ? "1" : ""}">
      <div class="field"><label>岗位方向</label><select name="direction_id" required>${optionsHtml(directionOptions, activeDirection)}</select></div>
      <div class="field"><label>版本名称</label><input type="text" name="name" maxlength="200" required value="${esc(detail ? detail.name : "")}" placeholder="例如：AI 应用开发版"></div>
      <div class="field"><label>来源主简历（必填且显式）</label><select name="source_resume_id" data-resume-library-source ${requiresSource ? "required" : ""}>${optionsHtml(resumeOptions, defaultSource, requiresSource ? "请选择来源主简历" : "（保持未绑定，仅保存配置）")}</select></div>
      <div class="field"><label>项目选择与顺序（全不选=继承全部项目）</label><div data-resume-library-project-options>
        ${projectPickerHtml(projectOptions, selectedKeys)}
      </div>
      <p class="small muted" data-resume-library-projects-empty${projectOptions.length ? " hidden" : ""}>${defaultSource ? "该主简历未解析到项目章节，将整份继承原文。" : "请选择来源主简历后查看可继承的项目。"}</p>
      </div>
      <div class="field"><label>项目要点（仅配置/展示，最多 3 条）</label>
        <input type="text" name="rule_1" maxlength="500" value="${esc(rules[0] && rules[0].text ? rules[0].text : "")}" placeholder="例如：先讲业务影响">
        <input type="text" name="rule_2" maxlength="500" value="${esc(rules[1] && rules[1].text ? rules[1].text : "")}">
        <input type="text" name="rule_3" maxlength="500" value="${esc(rules[2] && rules[2].text ? rules[2].text : "")}">
      </div>
      <div class="field"><label>求职策略预设（默认开启，可按版本关闭）</label>
        ${presetCheckboxesHtml(detail && detail.strategy_presets)}
      </div>
      <div class="field"><label>同步方式</label><select name="sync_mode">
        <option value="auto"${text(detail && detail.sync_mode) === "auto" || !detail ? " selected" : ""}>自动同步（来源保存后）</option>
        <option value="manual"${text(detail && detail.sync_mode) === "manual" ? " selected" : ""}>手动同步</option>
        <option value="paused"${text(detail && detail.sync_mode) === "paused" ? " selected" : ""}>暂停自动同步</option>
      </select></div>
      <div class="actions"><button class="btn btn-ghost" type="button" data-action="close-modal">取消</button><button class="btn btn-primary" type="submit">保存</button></div>
    </form>`,
  );
}

function openDirectionEditor(direction = null) {
  showModal(
    direction ? "编辑岗位方向" : "新增岗位方向",
    `<form data-form="resume-library-direction">
      <input type="hidden" name="direction_id" value="${esc(direction ? direction.direction_id : "")}">
      <div class="field"><label>方向名称</label><input type="text" name="name" maxlength="80" required value="${esc(direction ? direction.name : "")}" placeholder="例如：数据产品经理版"></div>
      <div class="field"><label>说明（可选）</label><textarea name="description" rows="3" maxlength="500">${esc(direction ? direction.description : "")}</textarea></div>
      <div class="actions"><button class="btn btn-ghost" type="button" data-action="close-modal">取消</button><button class="btn btn-primary" type="submit">保存</button></div>
    </form>`,
  );
}

export function templateCreationPlan(directions = [], templates = []) {
  const existingNames = new Set(
    safeList(directions)
      .map((item) => text(item && item.name).toLowerCase())
      .filter(Boolean),
  );
  const planned = new Set();
  const missing = [];
  safeList(templates).forEach((template) => {
    const name = text(template && template.name);
    const key = name.toLowerCase();
    if (!name || existingNames.has(key) || planned.has(key)) return;
    planned.add(key);
    missing.push({ name, description: text(template.hint) });
  });
  return missing;
}

function openTemplatePicker() {
  const templates = safeList(
    state.resumeDirectionCatalog && state.resumeDirectionCatalog.templates,
  );
  if (!templates.length) {
    showModal(
      "可选的推荐模板",
      `<p class="small muted" data-resume-templates-empty>推荐模板加载失败或当前不可用，请刷新重试；仍可直接新增自定义方向。</p>
      <div class="actions"><button class="btn btn-ghost" type="button" data-action="close-modal">关闭</button></div>`,
    );
    return;
  }
  showModal(
    "可选的推荐模板",
    `<p class="small muted">四个模板只在确认后一次创建为普通自定义方向，不会自动绑定简历；关闭或取消不会创建任何方向，也不会改动已有方向与归属。</p>
    <div class="graft-version-library__grid" data-resume-template-grid>${templates.map((item) => `
      <article class="graft-version-card">
        <strong>${esc(item.name)}</strong><p class="small muted">${esc(item.hint || "")}</p>
      </article>`).join("")}</div>
    <div class="actions">
      <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
      <button class="btn btn-primary" type="button" data-action="resume-library-templates-apply">一键创建四个方向</button>
    </div>`,
  );
}

export async function resumeLibraryAction(button, action) {
  const id = text(button && button.dataset.id);
  const direction = safeList(state.resumeDirections).find((item) => item.direction_id === id);
  if (action === "resume-library-direction-create") {
    openDirectionEditor();
    return false;
  }
  if (action === "resume-library-templates") {
    openTemplatePicker();
    return false;
  }
  if (action === "resume-library-templates-apply") {
    const templates = safeList(
      state.resumeDirectionCatalog && state.resumeDirectionCatalog.templates,
    );
    if (!templates.length) {
      toast("推荐模板不可用：未能读取服务端模板目录，请刷新重试。", "error");
      return false;
    }
    const plan = templateCreationPlan(state.resumeDirections, templates);
    if (!plan.length) {
      closeModal();
      toast("四个推荐方向已存在，已保留原有方向与归属。", "info");
      return true;
    }
    let created = 0;
    let failed = 0;
    for (const item of plan) {
      try {
        await api("/api/resume-directions", {
          method: "POST",
          body: JSON.stringify(item),
        });
        created += 1;
      } catch {
        failed += 1;
      }
    }
    closeModal();
    if (failed) {
      toast(
        `已创建 ${created} 个推荐方向，${failed} 个未能创建（可能已存在），可稍后重试。`,
        created ? "info" : "error",
      );
    } else {
      toast(`已一键创建 ${created} 个推荐方向，可继续改名或创建方向版本。`, "success");
    }
    return true;
  }
  if (action === "resume-library-direction-edit") {
    if (direction) openDirectionEditor(direction);
    return false;
  }
  if (action === "resume-library-direction-archive") {
    await api(`/api/resume-directions/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ archived: true }) });
    toast("方向已归档，已有版本仍保留。", "success");
    return true;
  }
  if (action === "resume-library-direction-up" || action === "resume-library-direction-down") {
    const ordered = safeList(state.resumeDirections)
      .slice()
      .sort((left, right) => Number(left.sort_order) - Number(right.sort_order));
    const index = ordered.findIndex((item) => item.direction_id === id);
    const target = action.endsWith("-up") ? index - 1 : index + 1;
    if (index < 0 || target < 0 || target >= ordered.length) return false;
    [ordered[index], ordered[target]] = [ordered[target], ordered[index]];
    await api("/api/resume-directions/order", {
      method: "PUT",
      body: JSON.stringify({ direction_ids: ordered.map((item) => item.direction_id) }),
    });
    return true;
  }
  if (action === "resume-library-variant-create") {
    await openVariantEditor(text(button.dataset.directionId));
    return false;
  }
  if (action === "resume-library-variant-edit") {
    const variant = safeList(state.resumeVariants).find((item) => item.resume_id === id);
    if (variant) await openVariantEditor(variant.direction_id, variant);
    return false;
  }
  if (action === "resume-library-variant-sync") {
    const result = await api(`/api/resume-variants/${encodeURIComponent(id)}/sync`, { method: "POST" });
    const syncState = text(result.variant && result.variant.sync_state);
    if (syncState && syncState !== "current") {
      toast(text(result.variant.sync_error) || "同步完成，但需要确认后才能更新。", "info");
    } else {
      toast(result.changed ? "方向版本已生成新内容版本。" : "已是最新同步结果。", "success");
    }
    return true;
  }
  if (action === "resume-library-variant-archive") {
    await api(`/api/resume-variants/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("方向版本已归档，来源主简历与历史仍保留。", "success");
    return true;
  }
  if (action === "resume-library-variant-detach") {
    await api(`/api/resume-variants/${encodeURIComponent(id)}/detach-source`, { method: "POST" });
    toast("已解除来源绑定，最后内容与历史已保留。", "success");
    return true;
  }
  if (action === "resume-library-variant-rebind") {
    const variant = safeList(state.resumeVariants).find((item) => item.resume_id === id);
    if (!variant) return false;
    await openVariantEditor(variant.direction_id, variant, true);
    return false;
  }
  return false;
}

export async function resumeLibrarySourceChanged(select) {
  const form = select.closest("form");
  const sourceId = text(select.value);
  if (!form) return;
  const currentKeys = selectedProjectKeys(form);
  const container = form.querySelector("[data-resume-library-project-options]");
  const hint = form.querySelector("[data-resume-library-projects-empty]");
  if (!container) return;
  if (!sourceId) {
    container.innerHTML = projectPickerHtml([], []);
    if (hint) {
      hint.hidden = false;
      hint.textContent = "请选择来源主简历后查看可继承的项目。";
    }
    return;
  }
  let projects = [];
  let failed = false;
  try {
    projects = await projectsForSource(sourceId);
  } catch {
    projects = [];
    failed = true;
  }
  const knownKeys = new Set(projects.map((project) => text(project.project_key)));
  const missing = currentKeys
    .filter((key) => !knownKeys.has(key))
    .map((key) => ({
      project_key: key,
      title: "当前来源中不存在，请重新选择",
      section: "",
    }));
  container.innerHTML = projectPickerHtml(
    [...missing, ...projects],
    currentKeys,
  );
  if (hint) {
    hint.hidden = projects.length > 0;
    hint.textContent = failed
      ? "项目列表加载失败，请重试或直接保存继承全部项目。"
      : projects.length
        ? ""
        : "该主简历未解析到项目章节，将整份继承原文。";
  }
}

function selectedProjectKeys(form) {
  const rows = Array.from(
    form.querySelectorAll("[data-resume-library-project-row]"),
  );
  return rows
    .map((row, index) => {
      const checkbox = row.querySelector("[data-resume-library-project]");
      const orderInput = row.querySelector("[data-resume-library-project-order]");
      if (!checkbox || !checkbox.checked) return null;
      return {
        key: text(checkbox.value),
        order: Number(orderInput && orderInput.value) || 0,
        index,
      };
    })
    .filter((item) => item && item.key)
    .sort((left, right) => (left.order || 9999) - (right.order || 9999) || left.index - right.index)
    .map((item) => item.key);
}

function selectedStrategyPresets(form) {
  const presets = {};
  STRATEGY_PRESETS.forEach((preset) => {
    const input = form.querySelector(
      `[data-resume-library-preset="${preset.key}"]`,
    );
    presets[preset.key] = Boolean(input && input.checked);
  });
  return presets;
}

export async function submitResumeLibraryDirection(data) {
  const directionId = text(data.direction_id);
  const payload = {
    name: text(data.name),
    description: text(data.description),
  };
  await api(
    directionId
      ? `/api/resume-directions/${encodeURIComponent(directionId)}`
      : "/api/resume-directions",
    {
      method: directionId ? "PATCH" : "POST",
      body: JSON.stringify(payload),
    },
  );
  closeModal();
  toast(directionId ? "方向已更新。" : "方向已创建。", "success");
  return true;
}

export async function submitResumeLibraryVariant(form, data) {
  const sourceId = text(data.source_resume_id);
  const directionId = text(data.direction_id);
  const name = text(data.name);
  const variantId = text(data.variant_id);
  const originalSource = text(data.original_source_resume_id);
  const requireSource = text(data.require_source) === "1";
  if (!directionId || !name) {
    throw new Error("岗位方向和版本名称均为必填");
  }
  if (requireSource && !sourceId) {
    throw new Error("请选择来源主简历");
  }
  if (variantId && originalSource && !sourceId) {
    throw new Error("如需解除来源绑定，请使用「解除来源」");
  }
  const keys = selectedProjectKeys(form);
  if (new Set(keys).size !== keys.length) {
    throw new Error("同一个项目不能在顺序中出现两次");
  }
  const originalKeys = text(data.original_selected_keys)
    .split(",")
    .map((key) => key.trim())
    .filter(Boolean);
  const selectionChanged = !variantId || keys.join(",") !== originalKeys.join(",");
  let availableProjects = [];
  if (sourceId) {
    try {
      availableProjects = await projectsForSource(sourceId);
    } catch {
      availableProjects = [];
    }
  }
  const byKey = new Map(
    availableProjects.map((project) => [project.project_key, project]),
  );
  const selectedProjects = [];
  if (selectionChanged) {
    keys.forEach((key) => {
      const project = byKey.get(key);
      if (!project) return;
      selectedProjects.push({
        project_key: project.project_key,
        title: project.title || "",
        section: project.section || "",
      });
    });
    if (selectedProjects.length !== keys.length) {
      throw new Error("所选项目已不在来源主简历中，请重新选择");
    }
  }
  const projectRules = ["rule_1", "rule_2", "rule_3"]
    .map((name) => text(data[name]))
    .filter(Boolean)
    .map((textValue) => ({ text: textValue }));
  const strategyPresets = selectedStrategyPresets(form);
  if (strategyPresets.max_three_projects && keys.length > 3) {
    throw new Error("已开启「每版最多 3 个项目」，请减少项目或关闭该预设");
  }
  const syncMode = text(data.sync_mode) || "auto";
  if (variantId) {
    if (sourceId !== originalSource) {
      await api(
        `/api/resume-variants/${encodeURIComponent(variantId)}/rebind-source`,
        {
          method: "POST",
          body: JSON.stringify({ source_resume_id: sourceId }),
        },
      );
    }
    const payload = {
      direction_id: directionId,
      name,
      project_rules: projectRules,
      strategy_presets: strategyPresets,
      sync_mode: syncMode,
    };
    if (selectionChanged) {
      payload.selected_projects = selectedProjects;
    }
    await api(`/api/resume-variants/${encodeURIComponent(variantId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    const synced = await api(
      `/api/resume-variants/${encodeURIComponent(variantId)}/sync`,
      { method: "POST" },
    );
    const syncState = text(synced && synced.variant && synced.variant.sync_state);
    if (syncState && syncState !== "current") {
      toast(
        text(synced.variant.sync_error) || "配置已保存，但需要确认后才能同步。",
        "info",
      );
    } else {
      toast("方向版本配置已保存并同步。", "success");
    }
  } else {
    const created = await api("/api/resume-variants", {
      method: "POST",
      body: JSON.stringify({
        direction_id: directionId,
        source_resume_id: sourceId,
        name,
        selected_projects: selectedProjects,
        project_rules: projectRules,
        strategy_presets: strategyPresets,
        sync_mode: syncMode,
      }),
    });
    if (created && created.warning === "projects_unparsed") {
      toast("方向版本已创建；未解析到项目章节，已整份继承来源。", "info");
    } else {
      toast("方向版本已创建。", "success");
    }
  }
  closeModal();
  return true;
}

export function formatResumeLibrarySyncDate(value) {
  return value ? formatDate(value) : "尚未同步";
}
