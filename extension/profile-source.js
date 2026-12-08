/* 扩展共享的纯函数：服务地址/令牌归一化、鉴权头、主简历默认选择。
 *
 * 同时被两条加载路径使用：
 * - background.js（MV3 classic service worker）用 importScripts 加载；
 * - node:vm 测试直接在同一上下文里求值。
 * 因此本文件不写 import/export 语句，只把 API 挂到 globalThis。 */

(function (global) {
  "use strict";

  const DEFAULT_SERVER = "http://127.0.0.1:8000";
  const AUTH_REQUIRED_MESSAGE =
    "本地服务已开启鉴权：请在扩展设置里填写访问令牌";
  const NO_RESUME_MESSAGE = "本地服务中还没有主简历，请先创建";

  /** 去掉首尾空白；非字符串（含 undefined/null/数字）一律视为未配置。 */
  function normalizeToken(value) {
    return typeof value === "string" ? value.trim() : "";
  }

  /** 服务地址：空值回落默认，去掉尾部斜杠，避免拼出双斜杠。 */
  function normalizeServer(value) {
    const raw = typeof value === "string" ? value.trim() : "";
    const base = raw || DEFAULT_SERVER;
    return base.replace(/\/+$/, "");
  }

  /** 只有在令牌非空时才生成 Authorization，绝不发送空 Bearer。 */
  function authHeaders(token) {
    const normalized = normalizeToken(token);
    return normalized ? { Authorization: `Bearer ${normalized}` } : {};
  }

  function resumeTimestamp(resume) {
    const value = resume && Number(resume.updated_at);
    return Number.isFinite(value) ? value : 0;
  }

  /** 稳定按 updated_at 降序；原数组不动。列表本身已排序，这里是兜底。 */
  function sortResumesByUpdated(resumes) {
    return (Array.isArray(resumes) ? resumes.slice() : []).sort(
      (a, b) => resumeTimestamp(b) - resumeTimestamp(a),
    );
  }

  /**
   * 默认主简历：已保存的 resumeId 仍在列表里就沿用；否则取最近更新的
   * 一份（updated_at 最大，同值保持原顺序）。空列表返回 ""。
   */
  function pickResumeId(resumes, savedResumeId) {
    const list = Array.isArray(resumes) ? resumes : [];
    if (!list.length) return "";
    const saved = typeof savedResumeId === "string" ? savedResumeId.trim() : "";
    if (saved && list.some((resume) => resume && resume.resume_id === saved)) {
      return saved;
    }
    const latest = sortResumesByUpdated(list)[0];
    return (latest && latest.resume_id) || "";
  }

  /** 下拉选项投影；丢弃没有 id 的条目，标题缺失时回落到 id。 */
  function toResumeOptions(resumes) {
    const list = sortResumesByUpdated(resumes);
    const options = [];
    for (const resume of list) {
      const resumeId = resume && resume.resume_id;
      if (!resumeId) continue;
      options.push({
        resumeId,
        title: (resume && resume.title) || resumeId,
      });
    }
    return options;
  }

  /**
   * HTTP 错误文案：401 明确指向鉴权配置，其余错误保持原有「本地服务
   * 不可用（HTTP xxx）」语义（详情请求传自己的 fallback）。
   */
  function httpErrorMessage(status, fallback) {
    if (status === 401) return AUTH_REQUIRED_MESSAGE;
    return fallback || `本地服务不可用（HTTP ${status}）`;
  }

  global.ResuAlignProfileSource = Object.freeze({
    DEFAULT_SERVER,
    AUTH_REQUIRED_MESSAGE,
    NO_RESUME_MESSAGE,
    normalizeToken,
    normalizeServer,
    authHeaders,
    sortResumesByUpdated,
    pickResumeId,
    toResumeOptions,
    httpErrorMessage,
  });
})(typeof globalThis !== "undefined" ? globalThis : this);
