// Start the app twice on one isolated SQLite database. Run from the repository root.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { chromium } = require("playwright");

const temp = fs.mkdtempSync(path.join(os.tmpdir(), "catalogguard-"));
const output = process.env.CG_SCREEN_DIR || path.join(temp, "screens");
fs.mkdirSync(output, {recursive: true});
const db = path.join(temp, "checks.sqlite3");
const python = process.env.PYTHON || "python";
const files = ["demo/supplier.csv", "demo/cards.csv"];
const initial = fs.readFileSync(files[1], "utf8");
const fixed = initial.replace("Количество в упаковке: 2 шт.", "Количество в упаковке: 1 шт.");
assert.notEqual(initial, fixed);
const errors = [];
const proof = {processes: [], reports: []};

async function serve(test, moduleName="catalogguard.web:app") {
  // port 0 lets the OS allocate a dedicated loopback port for this test.
  const child = spawn(python, ["-m","uvicorn",moduleName,"--host","127.0.0.1","--port","0"], {
    env: {...process.env, CATALOGGUARD_DB:db, CG_SIMULATION_DB:path.join(temp,"offline.db"), CATALOGGUARD_AI:"0", PYTHONUTF8:"1"}, windowsHide:true,
  });
  const done = once(child, "exit");
  const ready = new Promise((resolve,reject) => {
    let log = "";
    child.once("error", reject);
    child.once("exit", () => reject(new Error(log)));
    child.stderr.on("data", chunk => {
      log += chunk;
      const match = log.match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) resolve(match[0]);
    });
  });
  let timer;
  try {
    const url = await Promise.race([ready, new Promise((_,reject) => {
      timer = setTimeout(()=>reject(new Error("Uvicorn startup timed out")),15000);
    })]);
    proof.processes.push(child.pid);
    await test(url);
  } finally {
    clearTimeout(timer);
    if (child.exitCode === null) child.kill();
    await done;
  }
}
async function run() {
  const browser = await chromium.launch({headless:true});
  proof.browser = browser.version();
  try {
    for (const phase of ["before","after"]) {
      await serve(async url => {
        const page = await browser.newPage({viewport:{width:1366,height:940},locale:"ru-RU"});
        page.setDefaultTimeout(5000);
        const el = selector => page.locator(selector);
        const count = async (selector, n) => assert.equal(await el(selector).count(),n);
        const screen = name => page.screenshot({path:path.join(output,name+".png"),fullPage:true,animations:"disabled"});
        const fit = async () => assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth), true, "horizontal overflow");
        page.on("pageerror", e => errors.push(e.message));
        await page.goto(url);
        await fit();
        if (phase==="before") {
          await page.getByText(/Облако отключено/).waitFor();
          assert(await el("#useAi").isDisabled());
          const disabledReason = await el("#aiReason").innerText();
          assert.match(disabledReason, /Облако отключено/);
          assert.match(disabledReason, /Данные остаются на этом компьютере/);
          assert.equal(await el("#aiData").isVisible(), false);
          assert.equal(await el("#aiToggleSub").isVisible(), false);
          assert(!(await page.locator("body").innerText()).toLowerCase().includes("в облако уйдут"));
          await el("#checkBtn").click();
          await el("#formError").waitFor();
          await count("#historyList button",0);
        }
        for (const id of [1,2]) {
          const label = id===1?"A":"B";
          if (phase==="before") {
            if (id===2) await el("#newCheckBtn").click();
            await el("#supplierInput").setInputFiles(files[0]);
            await el("#cardsInput").setInputFiles(id===1 ? files[1] : {
              name:"cards-B.csv",mimeType:"text/csv",buffer:Buffer.from(fixed)
            });
            if (id===1) await screen("01-input");
            await el("#checkBtn").press("Enter");
          } else {
            await page.getByRole("button",{name:new RegExp("^Открыть запуск № "+id+" ")}).click();
          }
          await page.getByRole("heading",{name:"Запуск № "+id,exact:true}).waitFor();
          const totals=await el(".stat-value").allTextContents();
          assert.deepEqual(totals, id===1?["6","5","5"]:["6","4","4"]);
          await count(".card-item",6);
          const org=el(".card-item").filter({hasText:"ORG-003"});
          if (id===1) {
            assert.equal(await org.locator(".quote-text").innerText(),"«Количество в упаковке: 2 шт.»");
            assert.deepEqual((await org.locator(".value-text").allTextContents()).slice(0,2),["1","2"]);
          } else {
            assert.equal(await org.locator(".status").innerText(),"Без замечаний");
            await org.locator("button").press("Enter");
            await org.locator(".card-clean").waitFor();
          }
          await fit();
          await screen(phase+"-"+label);
          await el("#skuSearch").fill("org-003");
          await count(".card-item",1);
          if (phase==="after") {
            const button=page.getByRole("button",{name:"Скачать весь отчёт",exact:true});
            if (id===1) {
              await page.route("**/api/runs/1/xlsx", route=>route.fulfill({
                status:422,json:{detail:"Не удалось сформировать Excel"}
              }),{times:1});
              await button.click();
              await el("#downloadError").waitFor();
              assert.match(await el("#downloadError").innerText(),/Excel/);
              await count(".card-item",1);
              assert(await button.isEnabled());
            }
            if (id===2) await el("#statusFilter").selectOption("clean");
            await count(".card-item",1);
            const [file]=await Promise.all([
              page.waitForEvent("download"),button.click()
            ]);
            assert.equal(await el("#downloadError").isVisible(),false);
            await screen("filtered-"+label);
            assert.equal(file.suggestedFilename(),"CatalogGuard-"+id+".xlsx");
            const saved=path.join(output,file.suggestedFilename());
            await file.saveAs(saved);
            assert.equal(fs.readFileSync(saved).subarray(0,2).toString(),"PK");
            await count(".card-item",1);
            assert.equal(await el("#skuSearch").inputValue(),"org-003");
          }
          await el("#statusFilter").selectOption("conflict");
          await count(".card-item",id===1?1:0);
          await el("#resetFiltersBtn").click();
          await count(".card-item",6);
          await el("#statusFilter").selectOption("clean");
          await count(".card-item",id);
          await el("#resetFiltersBtn").click();
          const report=await (await page.request.get(url+"/api/runs/"+id)).json();
          if(phase==="before") proof.reports.push(report);
          else assert.deepEqual(report,proof.reports[id-1]);
        }
        if (phase==="before") {
          await el("#newCheckBtn").click();
          await el("#supplierInput").setInputFiles(files[0]);
          await el("#cardsInput").setInputFiles(files[0]);
          await el("#checkBtn").click();
          await el("#formError").waitFor();
          assert.match(await el("#formError").innerText(),/заголовок/);
          assert.equal(await el("#reportContent").isVisible(),false);
          await count("#historyList button",2);
          await screen("invalid");
        } else {
          await page.setViewportSize({width:360,height:800});
          await page.getByRole("button",{name:/^Открыть запуск № 1 /}).click();
          await page.getByRole("heading",{name:"Запуск № 1",exact:true}).waitFor();
          await screen("mobile-report");
          await fit();
          const history = await el("#historyList").boundingBox();
          for (const row of await el("#historyList button").all()) {
            const box = await row.boundingBox();
            assert(box.x >= history.x && box.x + box.width <= history.x + history.width,
              "History item clipped at 360px");
          }
          await el("#newCheckBtn").click();
          await screen("mobile-input");
          await fit();
          await el("#demoBtn").click();
          await page.getByRole("heading",{name:"Запуск № 3",exact:true}).waitFor();
          const demo=await (await page.request.get(url+"/api/runs/3")).json();
          assert.deepEqual(demo.cards,proof.reports[0].cards);
          assert.deepEqual(demo.summary,proof.reports[0].summary);
        }
        await page.close();
        if (phase==="before") {
          const failed = await browser.newPage({viewport:{width:1366,height:940},locale:"ru-RU"});
          failed.setDefaultTimeout(5000);
          failed.on("pageerror", e => errors.push(e.message));
          await failed.route("**/api/config", route => route.abort());
          await failed.goto(url);
          await failed.getByText(/Не удалось получить настройки ИИ/).waitFor();
          assert.match(await failed.locator("#aiReason").innerText(), /Данные остаются на этом компьютере/);
          assert.equal(await failed.locator("#aiData").isVisible(), false);
          assert.equal(await failed.locator("#aiToggleSub").isVisible(), false);
          await failed.close();
        }
      });
    }
    await serve(async url => {
      const page = await browser.newPage({viewport:{width:1366,height:940},locale:"ru-RU"});
      page.setDefaultTimeout(5000);
      page.on("pageerror", e => errors.push(e.message));
      const el = selector => page.locator(selector);
      const actions=[];
      page.on("request",r=>{
        if (r.method()==="POST") actions.push(r.headers()["x-catalogguard-ai"] || "local");
      });
      await page.goto(url);
      await el("#useAi:enabled").waitFor();
      assert(!await el("#useAi").isChecked());
      assert.match(await el("#aiReason").innerText(), /только локальная сверка.*Данные остаются на этом компьютере/);
      assert.equal(await el("#aiData").isVisible(), true);
      assert.match(await el("#aiDataTitle").innerText(), /^Если включить ИИ/);
      assert.match(await el("#aiDataTitle").innerText(), /артикул.*материал.*цвет.*размеры.*количество.*заголовок.*описание/i);
      assert.match(await el("#aiLimitNote").innerText(), /До 6 совпавших/);
      assert.match(await el("#aiModelNote").innerText(), /ИМИТАЦИЯ ОТВЕТОВ API/);
      await el("#useAi").check();
      assert.match(await el("#aiReason").innerText(), /При запуске.*будут переданы/);
      assert.match(await el("#aiDataTitle").innerText(), /^При запуске.*артикул.*описание/i);
      await el("#useAi").uncheck();
      assert.match(await el("#aiReason").innerText(), /только локальная сверка/);
      assert.match(await el("#aiDataTitle").innerText(), /^Если включить ИИ/);
      await el("#useAi").check();
      await el("#demoBtn").click();
      await el("#formProgress").waitFor();
      assert(await el("#demoBtn").isDisabled());
      await el("#aiWarnings").waitFor();
      assert.match(await el("#aiCoverage").innerText(),/2 из 6/);
      assert.equal(await el("#statIssues").innerText(),"5");
      const warnings=await el("#aiWarningsList").innerText();
      for (const token of ["ORG-003","CG-001","CG-002","CG-004","403","JSON","цитата","ожидания"])
        assert(warnings.includes(token),warnings);
      const [dl]=await Promise.all([page.waitForEvent("download"),el("#downloadXlsxBtn").click()]);
      await dl.saveAs(path.join(output,"simulated-errors.xlsx"));
      await page.screenshot({path:path.join(output,"simulated-errors.png"),fullPage:true});
      await el("#statusFilter").selectOption("clean");
      assert.equal(await el(".card-item").count(),0);
      await el("#newCheckBtn").click();
      assert(!await el("#useAi").isChecked());
      assert.match(await el("#aiReason").innerText(), /только локальная сверка/);
      assert.match(await el("#aiDataTitle").innerText(), /^Если включить ИИ/);
      await el("#supplierInput").setInputFiles(files[0]);
      await el("#cardsInput").setInputFiles(files[1]);
      await el("#useAi").check();
      await el("#checkBtn").click();
      await el("#aiWarnings").waitFor();
      await page.reload();
      await page.getByRole("button",{name:/^Открыть запуск № 1 /}).click();
      await el("#aiWarnings").waitFor();
      assert.equal(await el("#aiWarningsList").innerText(),warnings);
      assert.equal(await el("#headerModePill").innerText(),"Правила + ИИ");
      await page.setViewportSize({width:360,height:800});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),"mobile AI overflow");
      await el("#newCheckBtn").click();
      await el("#demoBtn").click();
      await el("#reportContent").waitFor();
      assert(!await el("#aiPanel").isVisible());
      assert.deepEqual(actions,["1","1","local"]);
      proof.simulated={warnings,actions};
      await page.close();
    }, "tests.ai_stub:app");
    assert.deepEqual(errors,[]);
    assert.notEqual(proof.processes[0],proof.processes[1]);
    fs.writeFileSync(path.join(output,"browser.json"),JSON.stringify(proof,null,2));
    console.log("OK",proof.browser,proof.processes,"A/B, invalid upload, filters, restart, 360px, demo",output);
  } finally {
    await browser.close();
    if (fs.existsSync(db)) fs.unlinkSync(db);
    const offline = path.join(temp,"offline.db");
    if (fs.existsSync(offline)) fs.unlinkSync(offline);
    if (!fs.readdirSync(temp).length) fs.rmdirSync(temp);
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
