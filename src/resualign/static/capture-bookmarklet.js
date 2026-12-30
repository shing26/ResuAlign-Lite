/* ResuAlign generic capture bookmarklet (RA-INTAKE-1).
 *
 * The workbench substitutes the two placeholders below with the local server
 * origin and the pairing token generated in settings, then wraps the source
 * into a javascript: bookmark. No real token is stored in this file.
 *
 * Contract: any page, no site-specific DOM selectors, no cookies or login
 * state. It only reads document.title, location.href, the current selection
 * (preferred) or document.body.innerText, and POSTs that snapshot to the
 * loopback capture endpoint. Parsing happens in the workbench.
 */
(function () {
  "use strict";

  var SERVER = "__RESUALIGN_SERVER__";
  var TOKEN = "__RESUALIGN_TOKEN__";

  function selectedText() {
    try {
      var selection = window.getSelection ? window.getSelection() : null;
      return selection ? String(selection.toString() || "").trim() : "";
    } catch (error) {
      return "";
    }
  }

  function visibleText() {
    var selected = selectedText();
    if (selected) return selected;
    var body = document.body;
    if (!body || typeof body.innerText !== "string") return "";
    return body.innerText.replace(/\u00a0/g, " ").trim();
  }

  function fail(message) {
    window.alert("ResuAlign 捕获失败：" + message);
  }

  function readableError(body, status) {
    if (body && body.detail) {
      if (typeof body.detail === "string") return body.detail;
      var reason = body.detail.reason || body.detail.message;
      if (reason) {
        return reason + (body.detail.action ? "（" + body.detail.action + "）" : "");
      }
    }
    return "本地服务返回 HTTP " + status;
  }

  var text = visibleText();
  if (!text) {
    fail("当前页面没有可捕获的可见正文；请先选中岗位描述文本，或滚动到正文后再点击。");
    return;
  }

  var server = String(SERVER).replace(/\/+$/, "");
  var payload = {
    title: String(document.title || "").slice(0, 200),
    url: String(location.href || ""),
    text: text,
  };

  fetch(server + "/api/capture", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-ResuAlign-Token": TOKEN,
    },
    body: JSON.stringify(payload),
  })
    .then(function (response) {
      return response
        .json()
        .catch(function () {
          return {};
        })
        .then(function (body) {
          return { ok: response.ok, status: response.status, body: body };
        });
    })
    .then(function (result) {
      if (!result.ok) {
        fail(readableError(result.body, result.status));
        return;
      }
      var captureId = result.body && result.body.capture_id;
      if (!captureId) {
        fail("本地服务未返回捕获编号");
        return;
      }
      window.open(
        server + "/#/capture/" + encodeURIComponent(captureId),
        "_blank",
        "noopener",
      );
    })
    .catch(function () {
      fail(
        "无法连接本地 ResuAlign 服务：请确认服务已启动，并在浏览器提示时允许访问本机网络。",
      );
    });
})();
