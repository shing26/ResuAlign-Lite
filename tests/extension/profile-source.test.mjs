import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const EXT = join(here, "../../extension");

/** profile-source.js 是给 classic service worker 用 importScripts 加载的，
 * 所以通过 vm 求值并读取 globalThis 上的 API（与 background.js 同一加载方式）。 */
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
  { resume_id: "r-old", title: "旧主简历", updated_at: 100 },
  { resume_id: "r-new", title: "新主简历", updated_at: 200 },
];

test("normalizeToken 去空白并把非字符串视为未配置", () => {
  assert.equal(source.normalizeToken("  abc  "), "abc");
  assert.equal(source.normalizeToken(""), "");
  assert.equal(source.normalizeToken("   "), "");
  assert.equal(source.normalizeToken(undefined), "");
  assert.equal(source.normalizeToken(null), "");
  assert.equal(source.normalizeToken(123), "");
  assert.equal(source.normalizeToken({ token: "abc" }), "");
});

test("authHeaders 只在令牌非空时生成 Bearer", () => {
  // vm 里创建的对象跨 realm，用 JSON 比较值而不是原型链。
  assert.equal(
    JSON.stringify(source.authHeaders("abc")),
    JSON.stringify({ Authorization: "Bearer abc" }),
  );
  assert.equal(
    JSON.stringify(source.authHeaders("  abc  ")),
    JSON.stringify({ Authorization: "Bearer abc" }),
  );
  assert.deepEqual(Object.keys(source.authHeaders("")), []);
  assert.deepEqual(Object.keys(source.authHeaders("   ")), []);
  assert.deepEqual(Object.keys(source.authHeaders(undefined)), []);
});

test("normalizeServer 回落到默认地址并去掉尾部斜杠", () => {
  assert.equal(source.normalizeServer(""), source.DEFAULT_SERVER);
  assert.equal(source.normalizeServer(undefined), source.DEFAULT_SERVER);
  assert.equal(
    source.normalizeServer("http://127.0.0.1:8000///"),
    "http://127.0.0.1:8000",
  );
  assert.equal(source.normalizeServer(" http://localhost:9000 "), "http://localhost:9000");
});

test("pickResumeId 已保存优先，否则取最近更新", () => {
  // 已保存且在列表里 → 原样沿用，即使它不是最近更新的。
  assert.equal(source.pickResumeId(RESUMES, "r-old"), "r-old");
  // 未保存 → 按 updated_at 取最新，而不是数组第一项。
  assert.equal(source.pickResumeId(RESUMES, ""), "r-new");
  assert.equal(source.pickResumeId(RESUMES, undefined), "r-new");
  // 已保存但已删除 → 回落到最近更新。
  assert.equal(source.pickResumeId(RESUMES, "removed"), "r-new");
  // 空列表/非法入参 → 空字符串。
  assert.equal(source.pickResumeId([], "r-old"), "");
  assert.equal(source.pickResumeId(undefined, "r-old"), "");
  assert.equal(source.pickResumeId(null, "r-old"), "");
});

test("pickResumeId 对相同 updated_at 保持原顺序", () => {
  const tied = [
    { resume_id: "first", title: "A", updated_at: 100 },
    { resume_id: "second", title: "B", updated_at: 100 },
  ];
  assert.equal(source.pickResumeId(tied, ""), "first");
});

test("toResumeOptions 降序投影并丢弃无 id 条目", () => {
  const options = source.toResumeOptions([
    ...RESUMES,
    { resume_id: "", title: "坏数据", updated_at: 300 },
    { title: "缺 id", updated_at: 400 },
  ]);
  assert.equal(
    JSON.stringify(options),
    JSON.stringify([
      { resumeId: "r-new", title: "新主简历" },
      { resumeId: "r-old", title: "旧主简历" },
    ]),
  );
});

test("toResumeOptions 标题缺失时回落到 resumeId", () => {
  const options = source.toResumeOptions([
    { resume_id: "r-x", updated_at: 1 },
  ]);
  assert.equal(
    JSON.stringify(options),
    JSON.stringify([{ resumeId: "r-x", title: "r-x" }]),
  );
});

test("httpErrorMessage 把 401 指向鉴权配置，其余保持原语义", () => {
  assert.equal(source.httpErrorMessage(401), source.AUTH_REQUIRED_MESSAGE);
  assert.match(source.httpErrorMessage(401), /请在扩展设置里填写访问令牌/);
  assert.equal(
    source.httpErrorMessage(500),
    "本地服务不可用（HTTP 500）",
  );
  assert.equal(
    source.httpErrorMessage(404, "档案获取失败（HTTP 404）"),
    "档案获取失败（HTTP 404）",
  );
});
