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

async function serve(test) {
  // port 0 lets the OS allocate a dedicated loopback port for this test.
  const child = spawn(python, ["-m","uvicorn","catalogguard.web:app","--host","127.0.0.1","--port","0"], {
    env: {...process.env, CATALOGGUARD_DB:db, PYTHONUTF8:"1"}, windowsHide:true,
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
      });
    }
    assert.deepEqual(errors,[]);
    assert.notEqual(proof.processes[0],proof.processes[1]);
    fs.writeFileSync(path.join(output,"browser.json"),JSON.stringify(proof,null,2));
    console.log("OK",proof.browser,proof.processes,"A/B, invalid upload, filters, restart, 360px, demo",output);
  } finally {
    await browser.close();
    if (fs.existsSync(db)) fs.unlinkSync(db);
    if (!fs.readdirSync(temp).length) fs.rmdirSync(temp);
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
