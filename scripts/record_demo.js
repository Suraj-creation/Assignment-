// Records a captioned session of the console as a .webm video (convert to docs/demo.mp4 with ffmpeg).
// Needs Playwright and the app on port 8000. Works with LLM_MODE=live or replay; captions say which.
//   OPS_PASSWORD=... node scripts/record_demo.js <output folder>
// Database shots use local psql and mongosh (PSQL, MONGOSH and PGPASSWORD override the defaults),
// or the containers named in PG and MONGO.
const {chromium} = require("playwright");
const {execFileSync} = require("child_process");
const fs = require("fs");
const path = require("path");

const out = process.argv[2];
const repo = path.join(__dirname, "..");
const size = {width: 1280, height: 800};
const start = Date.now();

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: size, recordVideo: {dir: out, size},
    httpCredentials: {username: "ops", password: process.env.OPS_PASSWORD},
  });
  const page = await context.newPage();
  page.on("dialog", (d) => d.accept());
  const wait = (seconds) => page.waitForTimeout(seconds * 1000);

  async function caption(text, seconds) {
    await page.evaluate((t) => {
      let bar = document.getElementById("caption");
      if (!bar) {
        bar = document.createElement("div");
        bar.id = "caption";
        bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:99;background:#10222fF2;" +
          "color:#fff;font:600 21px/1.4 system-ui,sans-serif;padding:15px 40px;text-align:center";
        document.body.style.paddingBottom = "110px";
        document.body.append(bar);
        const room = document.createElement("style");  // keep the keypad above the caption
        room.textContent = "@media (min-width: 1151px) { aside { height: calc(100vh - 190px) !important } }";
        document.head.append(room);
      }
      const dialog = document.querySelector("dialog[open]");
      (dialog ?? document.body).append(bar);
      bar.textContent = t;
    }, text);
    await wait(seconds);
  }
  async function turn(action) {
    const before = await page.locator("#talk").innerHTML();
    await action();
    await page.waitForFunction((old) => {
      const talk = document.getElementById("talk");
      return talk.innerHTML !== old && talk.lastElementChild?.classList.contains("me") === false;
    }, before);
    await wait(2.6);
  }
  const key = (k) => turn(() => page.click(`#keys >> text="${k}"`));
  const say = (text) => turn(async () => {
    await page.locator("#text").pressSequentially(text, {delay: 28});
    await page.click('#say-form button:has-text("Send")');
  });
  const openCall = async (name, outcome) => {
    await page.locator("#calls li", {hasText: name}).filter({hasText: outcome}).first().locator("button").click();
    await wait(0.5);
  };
  const closeCall = () => page.keyboard.press("Escape");
  const look = (id) => page.evaluate((i) => document.getElementById(i).closest("section").scrollIntoView({behavior: "smooth"}), id);

  // 1. Start
  await page.goto("http://127.0.0.1:8000/");
  await wait(1);
  await page.click("#reset");
  const live = await page.evaluate(() => fetch("/api/day").then((r) => r.json()).then((d) => d.mode !== "replay"));
  const model = live ? "live model" : "recorded model answers, replayed";
  await caption("10 repair visits are booked for tomorrow. None is confirmed yet. 4 more customers are waiting.", 6);

  // 2. A Hindi call, live
  await caption(`A call in Hindi (${model}). The customer first presses 7, a wrong key.`, 2);
  await page.selectOption("#visit", "V04");
  await turn(() => page.click("#call"));
  await key("7");
  await caption("The wrong key is saved and the menu is repeated. Now 1: confirm.", 0.5);
  await key("1");
  await caption("The detail agent asks for the problem, a landmark and the time. The model turns speech into JSON.", 0.5);
  await say("फ्रिज से पानी टपक रहा है");
  await say("हनुमान मंदिर के पास");
  await say("हाँ, यही समय ठीक है");

  // 3. RAG that admits what it does not know
  await caption("Second call: a question the agent cannot fully answer.", 1.5);
  await page.selectOption("#visit", "V07");
  await wait(3);   // longer than one refresh of the page
  if (await page.locator("#visit").inputValue() !== "V07") throw new Error("The chosen visit was lost");
  await turn(() => page.click("#call"));
  await key("1");
  await say("The AC is not cooling. How much will the repair cost?");
  await caption("From the price list it gives only the ₹299 visit charge. It does not guess the rest: a colleague will call back.", 6);
  await say("Next to Green Park metro station");
  await say("Yes, 2 to 4 is fine");

  // 4. The whole day
  await caption(`Now the remaining 8 customers, called in parallel (scripted customers, ${model}).`, 3);
  await page.click("#run");
  await page.waitForFunction(() => document.getElementById("status").textContent.startsWith("Paused"), null, {timeout: 60000});
  await page.evaluate(() => window.scrollTo({top: 0, behavior: "smooth"}));
  await caption("The decision agent filled freed slots from the waiting list, after calling those customers too. Each choice has a reason.", 8);
  await openCall("Farah", "rescheduled");
  await caption("Asked for a full slot: the agent says so, offers real free times and books during the call.", 6);
  await closeCall();
  await openCall("Kavita", "unclear");
  await caption('"Sometime after lunch, maybe" is never booked. Still vague after two tries, so it goes to a person.', 6);
  await closeCall();
  await openCall("Sunita", "urgent");
  await caption("Burning smell: safety advice at once, and an urgent case. This rule works even if the model is down.", 6);
  await closeCall();

  // 5. Human handoff
  await caption("The graph is paused, with its state saved, until staff decide the visits on hold.", 0.5);
  await look("cases");
  await wait(4);
  await page.locator(".case", {hasText: "Sunita"}).locator('button:has-text("Keep the visit")').click();
  await wait(2.5);
  await page.locator(".case", {hasText: "Deepak"}).locator('button:has-text("Keep the visit")').click();
  await wait(2.5);
  await page.locator(".case", {hasText: "Suresh"}).locator('button:has-text("Cancel and free")').click();
  await caption("Two visits are kept. The one that never answered is cancelled, and the run finishes.", 3);
  await page.evaluate(() => window.scrollTo({top: 0, behavior: "smooth"}));
  await wait(3);

  // 6. The databases, real output
  const run = (file, args, input = "") => {
    const env = {...process.env, PGCLIENTENCODING: "UTF8", PGPASSWORD: process.env.PGPASSWORD ?? "postgres"};
    try { return execFileSync(file, args, {input, env, stdio: ["pipe", "pipe", "pipe"]}).toString(); }
    catch (error) { return error.stderr.toString(); }
  };
  const terminal = async (command, text) => page.setContent(
    `<body style="background:#10181f;color:#dfe8ee;margin:0;padding:26px;font:14px/1.5 monospace"><div style="color:#7fd1a6"></div><pre style="font:inherit;white-space:pre"></pre>`
  ).then(() => page.evaluate(([c, t]) => {
    document.querySelector("div").textContent = "$ " + c; document.querySelector("pre").textContent = t;
  }, [command, text]));
  const psql = (sql, ...args) => process.env.PG
    ? run("docker", ["exec", "-i", process.env.PG, "psql", "-U", "postgres", "-d", "repair", ...args], sql)
    : run(process.env.PSQL ?? "psql", ["-h", "127.0.0.1", "-U", "postgres", "-d", "repair", ...args], sql);
  const mongosh = (query) => process.env.MONGO
    ? run("docker", ["exec", "-i", process.env.MONGO, "mongosh", "repair", "--quiet", "--eval", query])
    : run(process.env.MONGOSH ?? "mongosh", ["mongodb://127.0.0.1:27017/repair", "--quiet", "--eval", query]);

  const schedule = fs.readFileSync(path.join(repo, "queries/schedule_by_technician.sql"), "utf8");
  await terminal("psql -f queries/schedule_by_technician.sql",
    psql(schedule, "-v", "day='2026-12-29'").split("\n").map((l) => l.slice(0, 135)).join("\n"));
  await caption("PostgreSQL holds the facts: here is tomorrow's schedule by technician.", 6);
  const twice = "UPDATE schedule SET technician_id = 'T1', slot = '09-11' WHERE visit_id = 'V04';";
  const refused = psql(twice, "-v", "ON_ERROR_STOP=1");
  if (!refused.includes("one_visit_per_technician_slot")) throw new Error(`Not refused: ${refused}`);
  await terminal(`psql -c "${twice}"`, refused);
  await caption("The same technician slot cannot be booked twice. The database itself refuses.", 6);
  const query = 'db.decision_logs.find({sent_to_human: true}, {_id: 0, customer: 1, "human.code": 1, case_status: 1}).forEach(c => print(JSON.stringify(c)))';
  await terminal(`mongosh repair --eval '${query}'`, mongosh(query));
  await caption("MongoDB holds transcripts, extracted JSON and decision logs: here are the cases sent to a human.", 6);
  await caption("Results for all 8 test cases, the design pages and setup steps are in the repository.", 4);

  await context.close();
  await browser.close();
  console.log(`recorded ${Math.round((Date.now() - start) / 1000)} s`);
})();
