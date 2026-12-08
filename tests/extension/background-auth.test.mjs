import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const EXT = join(here, "../../extension");

/** 在独立 vm 上下文里加载共享纯函数模块，取得其导出的常量。 */
function loadProfileSource() {
  const sandbox = {};
  const context = vm.createContext(sandbox);
  vm.runInContext(
    readFileSync(join(EXT, "profile-source.js"), "utf8"),
    context,
    { filename: "profile-source.js" },
  );
  return sandbox.ResuAlignProfileSource;
}

const source = loadProfileSource();

const RESUMES = [
  // 故意不按 updated_at 排序：默认选择必须按更新时间而不是数组下标。
  { resume_id: "r-old", title: "旧主简历", updated_at: 100 },
  { resume_id: "r-new", title: "新主简历", updated_at: 200 },
];

const PROFILE_BODY = {
  profile: { data: { basic: { name: "陈振成" } }, stale: false },
};

function jsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

/** 记录每次 fetch 的 {url, options}，由 handler 决定逐次响应。 */
function loadBackground(handler) {
  const calls = [];
  const listeners = [];
  const stored = [];
  const sandbox = {
    console: { warn() {}, log() {}, error() {} },
    fetch: (url, options) => {
      calls.push({ url, options });
      return Promise.resolve(handler(url, options, calls.length - 1));
    },
    chrome: {
      runtime: {
        onMessage: { addListener: (fn) => listeners.push(fn) },
      },
      storage: {
        local: {
          set: async (items) => {
            stored.push(items);
          },
        },
      },
    },
  };
  const context = vm.createContext(sandbox);
  // background.js 是 MV3 classic service worker，用 importScripts 加载共享模块。
  sandbox.importScripts = (name) => {
    vm.runInContext(
      readFileSync(join(EXT, name), "utf8"),
      context,
      { filename: name },
    );
  };
  vm.runInContext(
    readFileSync(join(EXT, "background.js"), "utf8"),
    context,
    { filename: "background.js" },
  );
  assert.equal(listeners.length, 1, "background registers one message listener");
  return { calls, listener: listeners[0], stored };
}

function send(listener, message) {
  return new Promise((resolve, reject) => {
    try {
      const keepAlive = listener(message, {}, resolve);
      assert.equal(keepAlive, true, "async handler keeps sendResponse alive");
    } catch (error) {
      reject(error);
    }
  });
}

function resumeRoutes(listStatus = 200, detailStatus = 200) {
  return (url) => {
    if (url.endsWith("/api/master-resumes")) {
      return jsonResponse(listStatus, RESUMES);
    }
    if (url.includes("/api/master-resumes/")) {
      return jsonResponse(detailStatus, PROFILE_BODY);
    }
    throw new Error(`unexpected fetch: ${url}`);
  };
}

test("有 token 时列表与详情请求都带 Bearer 头", async () => {
  const { calls, listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "  secret-token  ",
  });
  assert.equal(response.ok, true);
  assert.equal(calls.length, 2);
  assert.equal(calls[0].url, "http://127.0.0.1:8000/api/master-resumes");
  // 首尾空白在归一化时去掉，不会进入请求头。
  assert.equal(calls[0].options.headers.Authorization, "Bearer secret-token");
  assert.equal(calls[1].options.headers.Authorization, "Bearer secret-token");
});

test("无 token 时不发送 Authorization（更不能发空 Bearer）", async () => {
  for (const token of ["", "   ", undefined]) {
    const { calls, listener } = loadBackground(resumeRoutes());
    const response = await send(listener, {
      type: "fetch-profile",
      server: "http://127.0.0.1:8000",
      token,
    });
    assert.equal(response.ok, true);
    for (const call of calls) {
      assert.equal(
        "Authorization" in call.options.headers,
        false,
        `token ${JSON.stringify(token)} must not add an Authorization header`,
      );
    }
  }
});

test("指定 resumeId 时请求该份主简历", async () => {
  const { calls, listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000/",
    token: "",
    resumeId: "r-old",
  });
  assert.equal(response.ok, true);
  assert.equal(response.resumeId, "r-old");
  assert.equal(response.title, "旧主简历");
  assert.equal(calls[1].url, "http://127.0.0.1:8000/api/master-resumes/r-old");
});

test("未指定 resumeId 时取最近更新的一份", async () => {
  const { calls, listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "",
  });
  assert.equal(response.resumeId, "r-new");
  assert.equal(response.title, "新主简历");
  assert.equal(calls[1].url, "http://127.0.0.1:8000/api/master-resumes/r-new");
});

test("已保存的 resumeId 不在列表里时回落到最近更新的一份", async () => {
  const { calls, listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "",
    resumeId: "removed-resume",
  });
  assert.equal(response.ok, true);
  assert.equal(response.resumeId, "r-new");
  assert.equal(calls[1].url, "http://127.0.0.1:8000/api/master-resumes/r-new");
});

test("列表 401 返回可识别的鉴权文案，而不是本地服务不可用", async () => {
  const { listener } = loadBackground(resumeRoutes(401, 200));
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "",
  });
  assert.equal(response.ok, false);
  assert.equal(response.code, "auth_required");
  assert.equal(response.error, source.AUTH_REQUIRED_MESSAGE);
  assert.match(response.error, /访问令牌/);
  assert.doesNotMatch(response.error, /本地服务不可用/);
});

test("详情 401 同样返回鉴权文案", async () => {
  const { listener } = loadBackground(resumeRoutes(200, 401));
  const response = await send(listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "bad-token",
  });
  assert.equal(response.ok, false);
  assert.equal(response.code, "auth_required");
  assert.equal(response.error, source.AUTH_REQUIRED_MESSAGE);
  assert.doesNotMatch(response.error, /档案获取失败/);
});

test("非 401 错误保持原有语义", async () => {
  const listDown = loadBackground(resumeRoutes(500, 200));
  const listResponse = await send(listDown.listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "",
  });
  assert.equal(listResponse.ok, false);
  assert.equal(listResponse.code, "request_failed");
  assert.equal(listResponse.error, "本地服务不可用（HTTP 500）");

  const detailDown = loadBackground(resumeRoutes(200, 503));
  const detailResponse = await send(detailDown.listener, {
    type: "fetch-profile",
    server: "http://127.0.0.1:8000",
    token: "",
  });
  assert.equal(detailResponse.ok, false);
  assert.equal(detailResponse.code, "request_failed");
  assert.equal(detailResponse.error, "档案获取失败（HTTP 503）");
});

test("list-resumes 返回下拉选项与默认选中项", async () => {
  const { listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "list-resumes",
    server: "http://127.0.0.1:8000",
    token: "",
    resumeId: "r-old",
  });
  assert.equal(response.ok, true);
  assert.deepEqual([...response.resumes].map((item) => item.resumeId), [
    "r-new",
    "r-old",
  ]);
  assert.equal(response.selectedResumeId, "r-old");
});

test("list-resumes 未保存选择时默认最近更新的一份", async () => {
  const { listener } = loadBackground(resumeRoutes());
  const response = await send(listener, {
    type: "list-resumes",
    server: "http://127.0.0.1:8000",
    token: "",
    resumeId: "",
  });
  assert.equal(response.ok, true);
  assert.equal(response.selectedResumeId, "r-new");
});

test("list-resumes 也把 401 翻译成鉴权提示", async () => {
  const { listener } = loadBackground(resumeRoutes(401, 200));
  const response = await send(listener, {
    type: "list-resumes",
    server: "http://127.0.0.1:8000",
    token: "",
  });
  assert.equal(response.ok, false);
  assert.equal(response.code, "auth_required");
  assert.equal(response.error, source.AUTH_REQUIRED_MESSAGE);
});

test("select-resume 归一化并持久化 resumeId，拒绝空值", async () => {
  const { listener, stored } = loadBackground(resumeRoutes());
  const saved = await send(listener, {
    type: "select-resume",
    resumeId: "  r-old  ",
  });
  assert.equal(saved.ok, true);
  assert.equal(saved.resumeId, "r-old");
  assert.equal(JSON.stringify(stored), JSON.stringify([{ resumeId: "r-old" }]));

  const rejected = await send(listener, {
    type: "select-resume",
    resumeId: "   ",
  });
  assert.equal(rejected.ok, false);
  assert.equal(stored.length, 1, "empty selection must not overwrite storage");
});
