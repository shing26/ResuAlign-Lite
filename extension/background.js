/* MV3 service worker：代理本地 API 请求（content script 的 fetch 受页面
 * origin 的 CORS 限制，background 在 host_permissions 授权下不受限）。
 *
 * 可选鉴权：token 只在 chrome.storage.local（由 content 读取后经消息传入），
 * 非空时才附加 Authorization: Bearer；为空时与个人模式完全一致。
 * 主简历选择：未指定 resumeId 时沿用「最近更新」，指定时取该份。 */

importScripts("profile-source.js");

const source = globalThis.ResuAlignProfileSource;

class RequestError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "RequestError";
    this.status = status;
  }
}

function errorPayload(error) {
  return {
    ok: false,
    error: (error && error.message) || String(error),
    code: error && error.status === 401 ? "auth_required" : "request_failed",
  };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return false;
  if (msg.type === "fetch-profile") {
    fetchProfiles({
      server: msg.server,
      token: msg.token,
      resumeId: msg.resumeId,
    })
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => sendResponse(errorPayload(error)));
    return true; // 异步 sendResponse
  }
  if (msg.type === "list-resumes") {
    listResumes({
      server: msg.server,
      token: msg.token,
      resumeId: msg.resumeId,
    })
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => sendResponse(errorPayload(error)));
    return true;
  }
  if (msg.type === "select-resume") {
    // content script 只负责读配置；写入统一放在 background，保持侧栏
    // 不落盘任何偏好（暗色模式跟随系统，不采样不改写）。
    selectResume(msg.resumeId)
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => sendResponse(errorPayload(error)));
    return true;
  }
  return false;
});

/* 持久化主简历选择；拒收空值，避免把下拉清成未选择状态。 */
async function selectResume(resumeId) {
  const normalized = typeof resumeId === "string" ? resumeId.trim() : "";
  if (!normalized) {
    throw new Error("resumeId is required");
  }
  await chrome.storage.local.set({ resumeId: normalized });
  return { resumeId: normalized };
}

/* 拉列表；401 的文案由共享模块统一成鉴权提示，其余保持原语义。 */
async function requestResumeList({ server, token }) {
  const base = source.normalizeServer(server);
  const headers = source.authHeaders(token);
  const listRes = await fetch(`${base}/api/master-resumes`, { headers });
  if (!listRes.ok) {
    throw new RequestError(
      source.httpErrorMessage(
        listRes.status,
        `本地服务不可用（HTTP ${listRes.status}）`,
      ),
      listRes.status,
    );
  }
  const resumes = await listRes.json();
  if (!Array.isArray(resumes) || !resumes.length) {
    throw new Error(source.NO_RESUME_MESSAGE);
  }
  return { base, headers, resumes };
}

async function listResumes({ server, token, resumeId }) {
  const { resumes } = await requestResumeList({ server, token });
  return {
    resumes: source.toResumeOptions(resumes),
    selectedResumeId: source.pickResumeId(resumes, resumeId),
  };
}

async function fetchProfiles({ server, token, resumeId }) {
  const { base, headers, resumes } = await requestResumeList({ server, token });
  // 指定了 resumeId 就用它，否则（或已不存在时）取最近更新的一份。
  const selectedId = source.pickResumeId(resumes, resumeId);
  const chosen =
    resumes.find((resume) => resume && resume.resume_id === selectedId) ||
    resumes[0];
  // GET 单查才带 profile 与 stale 标志
  const detailRes = await fetch(
    `${base}/api/master-resumes/${encodeURIComponent(chosen.resume_id)}`,
    { headers },
  );
  if (!detailRes.ok) {
    throw new RequestError(
      source.httpErrorMessage(
        detailRes.status,
        `档案获取失败（HTTP ${detailRes.status}）`,
      ),
      detailRes.status,
    );
  }
  const detail = await detailRes.json();
  const profile = detail.profile;
  if (!profile || !profile.data) {
    throw new Error("该简历还没有结构化档案：请先在简历中心「生成档案」");
  }
  if (profile.stale) {
    console.warn("[ResuAlign] 档案已过期（简历内容在抽取后有改动）");
  }
  return {
    profiles: [
      { resumeId: chosen.resume_id, title: chosen.title, profile },
    ],
    resumeId: chosen.resume_id,
    title: chosen.title,
  };
}
