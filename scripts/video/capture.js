// Drives the console on port 8000 through the calls shown in the demo video and saves
// screenshots and the data the app stored. See README.md in this folder.
//   OPS_PASSWORD=... node scripts/video/capture.js <output folder>
// Database queries use local psql and mongosh (PSQL, MONGOSH and PGPASSWORD override the defaults).
const {chromium} = require("playwright");
const {execFileSync} = require("child_process");
const fs = require("fs");
const path = require("path");

const OUT = path.resolve(process.argv[2] ?? "video-work");
const SHOTS = path.join(OUT, "shots");
const URL = "http://127.0.0.1:8000/";

// Each call starts from fresh mock data, the same way the test cases run.
const CALLS = [
  {id: "1", visit: "V04", steps: ["key:7", "key:1", "फ्रिज से पानी टपक रहा है", "हनुमान मंदिर के पास", "हाँ, यही समय ठीक है"]},
  {id: "7", visit: "V07", steps: ["key:1", "How much will the repair cost?", "The AC is not cooling", "Green Park metro station", "Yes, that is fine"]},
  {id: "6", visit: "V06", steps: ["key:1", "There is a burning smell coming from the geyser"]},
  {id: "3", visit: "V03", steps: ["key:1", "Actually, I will not be home", "hangup"]},
  {id: "4", visit: "V09", steps: ["key:3", "Come sometime after lunch, maybe", "Okay, the first one", "The drum is not spinning", "Shiv temple"]},
  {id: "5", visit: "V05", steps: ["key:3", "Tomorrow between 2 and 4 in the afternoon", "Option 2 please", "It makes a loud noise", "State Bank"]},
  {id: "8", visit: "V08", steps: ["Do not call me again"]},
  {id: "2", visit: "V02", steps: ["no_answer"], attempts: 3},
];

(async () => {
  fs.mkdirSync(SHOTS, {recursive: true});
  const browser = await chromium.launch({channel: process.env.CHANNEL});
  const context = await browser.newContext({
    viewport: {width: 1440, height: 900},
    deviceScaleFactor: 2,
    colorScheme: "dark",
    reducedMotion: "reduce",
    httpCredentials: {username: process.env.OPS_USER ?? "ops", password: process.env.OPS_PASSWORD},
  });
  const page = await context.newPage();
  page.on("dialog", (dialog) => dialog.accept());
  await page.goto(URL);
  await page.waitForSelector("#schedule .cell");

  const api = (route, body) => page.evaluate(async ([route, body]) => {
    const response = await fetch(route, body === undefined ? {} : {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Requested-With": "capture"},
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`${route}: ${response.status}`);
    return response.json();
  }, [route, body]);
  const settle = async () => {
    await page.waitForFunction(() => document.getElementById("typing").hidden);
    await page.waitForTimeout(700);
  };
  const fresh = async () => {
    await api("/api/day/reset", {});
    await page.goto(URL);
    await page.waitForSelector("#schedule .cell");
    await page.waitForTimeout(400);
  };
  const shot = async (locator, name) => {
    await locator.screenshot({path: path.join(SHOTS, `${name}.png`), animations: "disabled"});
    return `shots/${name}.png`;
  };
  const view = async (name) => {
    await page.screenshot({path: path.join(SHOTS, `${name}.png`), animations: "disabled"});
    return `shots/${name}.png`;
  };

  const calls = {};
  for (const call of CALLS) {
    await fresh();
    const visit = (await api("/api/day")).to_call.find((v) => v.id === call.visit);
    const cell = page.locator("#schedule .cell", {has: page.getByRole("heading", {name: visit.customer})});
    // Remember the slot's place on the board: the name leaves the card if the visit moves.
    const at = await cell.evaluate((node) => [
      [...node.closest(".board").children].indexOf(node.parentElement),
      [...node.parentElement.children].indexOf(node),
    ]);
    const slot = page.locator(`#schedule > :nth-child(${at[0] + 1}) > :nth-child(${at[1] + 1})`);
    const states = [];
    const record = async (label, input) => {
      const name = `call${call.id}-${states.length}`;
      states.push({
        label, input,
        phone: await shot(page.locator("#phone"), `${name}-phone`),
        cell: await shot(slot, `${name}-cell`),
        agent: await page.locator("#talk .say:not(.me):not(.note)").allTextContents(),
      });
      await page.evaluate(() => window.scrollTo(0, 0));
    };

    await record("before");
    let attempt = 0;
    for (let round = 0; round < (call.attempts ?? 1); round++) {
      await page.selectOption("#visit", call.visit);
      await page.click("#call");
      await settle();
      attempt++;
      await record("greeting");
      for (const step of call.steps) {
        if (step.startsWith("key:")) await page.locator("#keys button", {hasText: step.slice(4)}).click();
        else if (step === "hangup") await page.locator("#moves button", {hasText: "Hang up"}).click();
        else if (step === "no_answer") await page.locator("#moves button", {hasText: "No answer"}).click();
        else {
          await page.fill("#text", step);
          await record("typing", step);
          await page.click("#say-form button.primary");
        }
        await settle();
        await record("reply", step);
      }
    }

    const id = `${call.visit}-live-${attempt}`;
    const day = await api("/api/day");
    const card = page.locator("#cases .case", {hasText: visit.customer});
    calls[call.id] = {
      visit, states,
      transcript: await api(`/api/calls/${id}`),
      decisions: day.decisions.filter((d) => d.visit_id === call.visit),
      cases: day.cases.filter((c) => c.visit_id === call.visit),
      caseShot: (await card.count()) ? await shot(card.first(), `call${call.id}-case`) : null,
      errors: day.error,
    };
    console.log(`case ${call.id}: ${calls[call.id].transcript.outcome}`);
  }

  // The whole day: all ten scripted customers, waiting-list offers, then staff decisions.
  const day = {};
  await fresh();
  day.ready = await view("day-ready");
  await page.click("#run");
  await page.waitForFunction(() => document.getElementById("status").dataset.state === "paused", null, {timeout: 180000});
  await page.waitForTimeout(1500);
  day.paused = await view("day-paused");
  day.pausedData = await api("/api/day");
  const activity = page.locator(".split");
  await activity.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  day.cases = await view("day-cases");
  await page.click("#tab-waiting");
  day.waiting = await view("day-waiting");
  await page.click("#tab-decisions");
  day.decisions = await view("day-decisions");

  // Move a held visit onto a slot somebody else already has: the app must refuse.
  const sunita = page.locator("#cases .case", {hasText: "Sunita Yadav"});
  await sunita.getByRole("button", {name: "Move to"}).click();
  await page.waitForSelector("#toast:not([hidden])");
  day.refusal = await page.textContent("#toast");
  day.refused = await view("day-refused");

  const settleDay = async () => {
    await page.waitForTimeout(600);
    await page.waitForFunction(() => document.getElementById("status").dataset.state !== "running", null, {timeout: 120000});
    await page.waitForTimeout(900);
  };
  for (;;) {
    const keep = page.getByRole("button", {name: "Keep the visit"});
    if (!(await keep.count())) break;
    await keep.first().click();
    await settleDay();
  }
  await page.goto(URL);
  await page.waitForSelector("#schedule .cell");
  await page.waitForTimeout(800);
  day.final = await view("day-final");
  day.finalData = await api("/api/day");

  const run = (file, args, input = "") => {
    const env = {...process.env, PGCLIENTENCODING: "UTF8", PGPASSWORD: process.env.PGPASSWORD ?? "postgres"};
    return execFileSync(file, args, {input, env, stdio: ["pipe", "pipe", "pipe"]}).toString();
  };
  const root = path.resolve(__dirname, "..", "..");
  day.sql = run(process.env.PSQL ?? "psql", [
    "-h", "127.0.0.1", "-U", "postgres", "-d", "repair", "-v", `day='${day.finalData.day}'`,
    "-f", path.join(root, "queries", "schedule_by_technician.sql"),
  ]);
  day.mongo = run(process.env.MONGOSH ?? "mongosh", [
    "mongodb://127.0.0.1:27017/repair", "--quiet", "--eval",
    'db.decision_logs.find({sent_to_human: true}, {_id: 0, customer: 1, "human.code": 1, "human.urgency": 1})' +
    ".forEach(c => print(JSON.stringify(c)))",
  ]);

  fs.writeFileSync(path.join(OUT, "capture.json"), JSON.stringify({calls, day}, null, 1));
  await browser.close();
  console.log("capture done");
})();
