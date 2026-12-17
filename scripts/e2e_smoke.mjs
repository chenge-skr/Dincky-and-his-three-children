#!/usr/bin/env node
// 轻量浏览器 E2E：用本机 Chrome + CDP 检查学习总览、复习队列、学习报告。
// 运行：node scripts/e2e_smoke.mjs
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { setTimeout as sleep } from "node:timers/promises";

const chrome =
  process.env.CHROME_PATH ||
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const port = Number(process.env.E2E_CDP_PORT || 9333);
const base = process.env.E2E_BASE_URL || "http://127.0.0.1:5173";
const api = process.env.E2E_API_URL || "http://127.0.0.1:8000";

async function resolveCourseId() {
  if (process.env.E2E_COURSE_ID) return process.env.E2E_COURSE_ID;
  const courses = await fetch(`${api}/courses`).then((response) => {
    if (!response.ok) throw new Error(`GET ${api}/courses -> ${response.status}`);
    return response.json();
  });
  const ready = courses.filter((course) => course.status === "ready");
  const picked =
    ready.find((course) => course.pack_id === "probability-v1") || ready[0];
  if (picked) return String(picked.id);
  // 空库时补建一门预置课，保证脚本在全新环境也能跑。
  const created = await fetch(`${api}/courses`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "steady", deadline_days: 7, daily_minutes: 30 }),
  }).then((response) => {
    if (!response.ok) throw new Error(`POST ${api}/courses -> ${response.status}`);
    return response.json();
  });
  return String(created.id);
}

const courseId = await resolveCourseId();
// 放在系统临时目录，避免 Vite 在 apps/web 下监听 Chrome 锁定的 profile 文件而崩溃。
const profile = mkdtempSync(join(tmpdir(), "ai-learning-e2e-"));

const child = spawn(
  chrome,
  [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-crash-reporter",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    "about:blank",
  ],
  { stdio: "ignore" },
);

let ws;
let nextId = 1;
const pending = new Map();

function connect(url) {
  return new Promise((resolve, reject) => {
    ws = new WebSocket(url);
    ws.addEventListener("open", resolve);
    ws.addEventListener("error", reject);
    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (!message.id || !pending.has(message.id)) return;
      const { resolve: done, reject: fail } = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) fail(new Error(JSON.stringify(message.error)));
      else done(message.result);
    });
  });
}

function command(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression) {
  const result = await command("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text || "evaluate failed");
  }
  return result.result?.value;
}

async function navigate(url) {
  await command("Page.navigate", { url });
  await sleep(900);
}

try {
  let ready = false;
  for (let i = 0; i < 30; i += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (response.ok) {
        ready = true;
        break;
      }
    } catch {
      // Chrome 还在启动
    }
    await sleep(250);
  }
  if (!ready) throw new Error("Chrome CDP 未启动");

  const target = await fetch(
    `http://127.0.0.1:${port}/json/new?${encodeURIComponent(`${base}/courses/${courseId}`)}`,
    { method: "PUT" },
  ).then((response) => response.json());
  await connect(target.webSocketDebuggerUrl);
  await command("Page.enable");
  await command("Runtime.enable");
  await command("Emulation.setDeviceMetricsOverride", {
    width: 1440,
    height: 1100,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await navigate(`${base}/courses/${courseId}`);
  await sleep(800);

  const overview = await evaluate(`(() => {
    const main = document.querySelector("main");
    const sections = main ? [...main.querySelectorAll("section")] : [];
    const find = (title) => sections.find((section) =>
      [...section.querySelectorAll("h2")].some((h) => h.textContent.trim() === title)
    );
    const materials = find("我的资料");
    return {
      title: document.querySelector("h1")?.textContent?.trim(),
      hasOverview: Boolean(main),
      hasCoverage: Boolean(find("覆盖情况")),
      hasMaterials: Boolean(materials),
      hasQaCard: Boolean(find("课内问答")),
      hasTermsCard: Boolean(find("双语术语本")),
      hasCollapseKey: main ? main.textContent.includes("收起") : false,
      hasLockedStage: main ? main.textContent.includes("未解锁") : false,
    };
  })()`);

  await navigate(`${base}/courses/${courseId}/reviews`);
  const reviews = await evaluate(
    `({ heading: document.querySelector("h1")?.textContent?.trim(), body: document.body.innerText.slice(0, 300) })`,
  );
  await navigate(`${base}/courses/${courseId}/report`);
  const report = await evaluate(
    `({ heading: document.querySelector("h1")?.textContent?.trim(), body: document.body.innerText })`,
  );

  const checks = {
    overviewLoaded: overview.title === "汇编语言" || Boolean(overview.title),
    noCoverage: !overview.hasCoverage,
    materialsPresent: overview.hasMaterials,
    noQaCard: !overview.hasQaCard,
    noTermsCard: !overview.hasTermsCard,
    noCollapseKey: !overview.hasCollapseKey,
    noLockedStage: !overview.hasLockedStage,
    reviewsPage: reviews.heading === "复习队列",
    reportPage:
      report.body.includes("结课验收") &&
      report.body.includes("能力雷达") &&
      report.body.includes("最近 7 天学习"),
  };
  console.log(JSON.stringify({ courseId, overview, reviews, report, checks }, null, 2));
  if (Object.values(checks).some((value) => !value)) {
    process.exitCode = 1;
  }
} finally {
  try {
    ws?.close();
  } catch {
    // ignore
  }
  child.kill();
  await sleep(250);
  try {
    rmSync(profile, { recursive: true, force: true });
  } catch {
    // 临时 profile 清理失败不影响测试结果
  }
}
