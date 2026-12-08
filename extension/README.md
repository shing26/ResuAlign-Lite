# ResuAlign 网申回填扩展（期一 MVP）

浏览器扩展（Chrome MV3）：读取本地 ResuAlign 服务的结构化档案，在任意
网申页面**逐字段点击填充**、跳转下一个空框、实验性一键全填。
数据全程本地：档案来自本机 ResuAlign 服务，不过任何第三方服务器。

## 加载（开发者模式）

1. Chrome 打开 `chrome://extensions/`，开启右上角「开发者模式」
2. 「加载已解压的扩展程序」→ 选择本 `extension/` 目录
3. 确保本地 ResuAlign 服务运行（默认 `http://127.0.0.1:8000`）
4. 在简历中心为目标简历「生成档案」（结构化抽取）

## 使用

1. 打开任意网申页面 → 点右下角「回填」悬浮按钮
2. 先点击网页上的输入框 → 再点侧边栏里的字段 → 内容自动填入
   （React/Vue 受控表单已兼容）
3. 「跳下一个空框」顺序填写不遗漏
4. 「一键全填（实验）」按 placeholder/label 模糊匹配所有字段——
   填完请逐项核对，下拉/级联选择器尚未支持（期二）

## 访问令牌（可选）

本地服务开启鉴权（`PERSONAL_MODE=0`）时，扩展需要在
`chrome.storage.local` 里配置访问令牌；未配置时按个人模式工作，
不会发送空的 Bearer 头。令牌只存本地扩展存储，不写页面 DOM、日志或 URL：

```js
// 在扩展的 service worker 控制台（chrome://extensions → 检查视图）执行一次
chrome.storage.local.set({ token: "<你的访问令牌>" });
// 清除令牌，回到个人模式
chrome.storage.local.remove("token");
```

鉴权失败（HTTP 401）时侧边栏会提示「本地服务已开启鉴权：请在扩展设置里
填写访问令牌」，而不是「本地服务不可用」。

## 主简历选择

侧边栏顶部的主简历下拉列出服务端全部主简历：默认选中已保存的
`resumeId`，没有保存过（或该简历已删除）时选最近更新的一份。
切换后会持久化 `resumeId` 到 `chrome.storage.local` 并立即重新拉取，
状态行显示当前使用的简历标题。

## 架构

- `fill-core.js`：纯函数核心（平铺档案/字段匹配/受控组件赋值/跳转），
  被 content script 动态 import，并由 `tests/extension/` node 测试覆盖
- `profile-source.js`：共享纯函数（令牌归一化/鉴权头/主简历默认选择），
  被 `background.js` 用 `importScripts` 加载
- `background.js`：代理本地 API 请求（绕开页面 origin 的 CORS 限制），
  可选附加 Bearer 令牌并支持指定主简历
- `content.js`：侧边栏 UI（Shadow DOM 隔离样式）+ DOM 操作
