# CatalogGuard

**[Русская версия](README.ru.md)** · [Walkthrough](DEMO.md) · [50-product experiment](experiments/catalog50/README.md) · [Acceptance log](ACCEPTANCE.md) · [Project brief](PROJECT_BRIEF.md)

CatalogGuard helps a catalog editor check Russian product listings against a supplier’s CSV before publication. It matches SKUs and shows the conflicting text, the supplier’s value, both row numbers and a suggested action. The editor can then send a complete Excel report to the person responsible for corrections.

For example, the listing for **ORG-003** promises two units. The supplier ships one. Here is what the editor sees after searching for that SKU.

![The listing says two units, the supplier says one. The report still counts all six products.](docs/screens/stage07/A-filtered.png)

**Python 3.14 · FastAPI · SQLite · openpyxl · Playwright**

The interface and sample listings are in Russian. The walkthrough translates the controls. All examples use synthetic data.

## Run the demo without an API key

Start Docker with Linux containers. Use a recent Docker Compose with `--wait` and a free port 8766. The first build needs internet access to fetch the base image and Python packages. From the directory containing `compose.yaml`, run

```console
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 60
docker compose ps
```

When `app` is **healthy**, open [http://127.0.0.1:8766/](http://127.0.0.1:8766/). If startup fails, inspect `docker compose logs --tail 60 app`.

1. Select **Запустить демо** (Run demo). Expect **6 listings and 5 findings**. To upload the same example manually, choose [supplier.csv](demo/supplier.csv) and [cards.csv](demo/cards.csv) and select **Проверить** (Check).
2. Search for `ORG-003`. Select **Скачать весь отчёт** (Download full report). [The workbook](DEMO.md) includes all six listings and all five findings even when only one SKU is visible.
3. Select **Новая проверка** (New check). Upload the same supplier file and [cards-B.csv](demo/cards-B.csv). This copy changes only the pack quantity for ORG-003. Expect **4 findings**, with the original report still available in the history.

To test persistence, recreate the container in the same project directory.

```console
docker compose down
docker compose up -d --wait --wait-timeout 60
```

Refresh the page and open the first run in **История запусков** (Run history). The timestamp, quotation and five findings should be unchanged. Stop the service with `docker compose down`. The named volume keeps the history. Adding `-v` removes it.

## What did DeepSeek add?

I prepared **50 synthetic listings with 30 pre-labelled issues** and compared the two modes on identical inputs. The rules found all 15 discrepancies in labelled fields and three warranty claims. DeepSeek added ten conflicts in descriptions and two warranty claims written in words. The service counted three overlapping findings only once.

| One controlled run | Rules | Rules + DeepSeek |
| --- | ---: | ---: |
| Correct findings | 18/30 | 30/30 |
| False positives / missed issues | 0 / 12 | 0 / 0 |
| Precision | 100% | 100% |
| Recall | 60% | 100% |
| F1 | 75% | 100% |
| Listings with every finding correct | 38/50 | 50/50 |
| Elapsed time for 50 listings | 2.14 ms | 43.85 s |
| API tokens | 0 | 18,556 |

**Recall increased by 40 percentage points on this dataset.** The extra coverage cost 50 sequential cloud calls. The provider reported 17,025 input tokens, including 5,856 cached tokens, and 1,531 output tokens. Timing includes parsing, rules and, where enabled, requests and response validation. It excludes the browser, database and Excel export. The median of 101 additional rules-only passes was 1.13 ms.

For example, H-045 describes a tray as 320 mm wide. The supplier specifies 26 cm, or 260 mm. Its labelled dimensions are correct, so the discrepancy only appears in prose.

The experiment used one model run and at most one labelled issue per listing. Results on independent catalogs with multiple issues may differ. This is a portfolio study using fictional products.

- [View the results](experiments/catalog50/preview.png) or open [report.html](experiments/catalog50/report.html) locally to explore all 50 SKUs. GitHub displays the HTML source. The downloaded file runs offline.
- Inspect the [protocol](experiments/catalog50/PROTOCOL.md), [labels](experiments/catalog50/labels.csv), [responses and counters](experiments/catalog50/observations.jsonl) and [metrics](experiments/catalog50/metrics.json).
- With the Python dependencies installed, run `python experiments/catalog50/analyze.py` to replay the saved responses without cloud access. It checks hashes and fails if the recorded inputs, rule implementation or results no longer match.

## Inputs and outputs

Use two UTF-8 CSVs, with or without a BOM, separated by semicolons. Each file accepts 1–50 records up to 1 MiB. Keep the header order shown below.

```text
sku;name;material;color;width_cm;depth_cm;height_cm;pack_qty
sku;title;bullet_1;bullet_2;bullet_3;bullet_4;description
```

SKUs are case-sensitive strings. Leading zeros are significant. The supplier file can contain extra products. The service checks only submitted listings, including single-item exports from [CatalogDraft](https://github.com/ergon73/catalogdraft).

The local rules check material, color, dimensions in centimeters (width × depth × height), pack quantity and explicit warranty periods. Use the Russian field labels in the example CSV. A malformed file stops the import. A content discrepancy becomes a finding. Reports retain quoted text and row numbers. [Status codes and file rules](docs/usage.ru.md) are documented in Russian.

## Python, CLI and optional cloud review

For the web app, use Python 3.14 in an isolated environment. The Compose demo always runs with AI disabled. The Python server uses port 8765 and has a separate history.

```console
python -m pip install -r requirements.txt
python -m uvicorn catalogguard.web:app --host 127.0.0.1 --port 8765
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). Stop with Ctrl+C. The rules-only CLI uses the Python standard library and writes JSON to stdout.

```console
python -m catalogguard demo/supplier.csv demo/cards.csv
```

To enable optional text review, sign in to [Ollama Cloud](https://docs.ollama.com/cloud) on the server machine and ensure the local Ollama client is running. Restart the Python server with the following PowerShell commands.

```powershell
$env:CATALOGGUARD_AI = "1"
python -m uvicorn catalogguard.web:app --host 127.0.0.1 --port 8765
```

Only selecting **Правила + ИИ** and starting a check sends data to `deepseek-v4.1-flash:1214-cloud`. Each matched SKU sends its material, color, dimensions, pack quantity, title and description. Use synthetic data. Each run accepts up to six matched listings with one request each and no automatic retry. A demo with AI selected can consume six requests. To disable the option, set `CATALOGGUARD_AI` to `0` and restart the server.

The server checks the response schema, SKU, field, supplier facts and verbatim quote. An unavailable service or invalid response leaves local findings intact. The UI and Excel identify incomplete checks. A human must review every suggestion.

## Verification and scope

With Python 3.14, Node.js 24 and npm, run the following from the project root.

```console
python -m pip install -r requirements-dev.txt
python -m pytest -q
npm ci --ignore-scripts --no-audit --no-fund
npx playwright install chromium
node tests/browser.cjs
```

**86 pytest tests passed** on Windows and Linux. Browser checks cover both reports, restarts, invalid inputs, Excel downloads, simulated API failures and a 360 px viewport. These tests use isolated databases and no model quota. [CI configuration](.github/workflows/ci.yml) and [acceptance evidence](ACCEPTANCE.md) are included. [GitHub Actions](https://github.com/ergon73/catalogguard/actions/runs/49961782902) passed both the test and Compose jobs. [Latest runs](https://github.com/ergon73/catalogguard/actions/workflows/ci.yml).

I defined the data contracts, built the checks with OpenCode and DeepSeek, labelled the benchmark and verified the exported results independently. [Before and after](docs/changes-07.md) shows how the file error messages and cloud disclosure changed after testing.

This is a single-user application without authentication. Keep it on loopback. SQLite stores reports with SKUs and excerpts. The app discards uploaded files after processing. The Python default is `data/catalogguard.sqlite3`. Set `CATALOGGUARD_DB` to change it. The [example settings](.env.example) are optional and are not loaded automatically. Local folders may sync to cloud storage.

The supplier table is the reference. CatalogGuard cannot establish its accuracy or enforce marketplace policies. The next evaluation should use independently labelled catalogs with multiple issues per listing.
