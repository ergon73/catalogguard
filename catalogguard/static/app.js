(() => {
  "use strict";

  const MAX_BYTES = 1048576;
  const SVG_NS = "http://www.w3.org/2000/svg";

  const STATUS_LABELS = {
    conflict: "Противоречие",
    missing: "Пропуск",
    unsupported: "Без подтверждения",
    review: "Нужна сверка",
    insufficient_data: "Недостаточно данных",
    no_source: "Нет источника",
    clean: "Без замечаний",
  };

  const FIELD_LABELS = {
    material: "Материал",
    color: "Цвет",
    dimensions: "Размеры",
    pack_qty: "Количество в упаковке",
    warranty: "Гарантия",
    sku: "Артикул",
  };

  const LOCATION_LABELS = {
    title: "Заголовок",
    bullet_1: "Пункт 1",
    bullet_2: "Пункт 2",
    bullet_3: "Пункт 3",
    bullet_4: "Пункт 4",
    description: "Описание",
    sku: "Артикул",
  };

  const ICON_PATHS = {
    chevron: ["m6 9 6 6 6-6"],
    alert: ["M12 4 3.5 19h17L12 4Z", "M12 10v4M12 16.5v.01"],
    checkCircle: ["M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z", "m8 12.5 2.7 2.7L16 9.5"],
  };

  const dateFormatter = new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

  const state = {
    runs: [],
    currentRun: null,
    selectedRunId: null,
    view: "form",
    busy: false,
    search: "",
    statusFilter: "all",
    expanded: new Set(),
    requestToken: 0,
    historyToken: 0,
    runAbort: null,
    historyAbort: null,
    downloadToken: 0,
    downloadAbort: null,
    aiConfig: {
      loaded: false,
      enabled: false,
      model: "",
      limit: 6,
      error: "",
    },
  };

  const els = {};

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function createIcon(name, size = 16) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    const paths = ICON_PATHS[name] || [];
    paths.forEach((d) => {
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", d);
      svg.append(path);
    });
    return svg;
  }

  function formatDateTime(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value ? String(value) : "—";
    return dateFormatter.format(date);
  }

  function plural(count, forms) {
    const n = Math.abs(Number(count) || 0) % 100;
    const n1 = n % 10;
    if (n > 10 && n < 20) return forms[2];
    if (n1 > 1 && n1 < 5) return forms[1];
    if (n1 === 1) return forms[0];
    return forms[2];
  }

  function formatBytes(bytes) {
    const size = Number(bytes) || 0;
    if (size < 1024) return `${size} Б`;
    if (size < 1024 * 1024) {
      return `${(size / 1024).toFixed(1).replace(".", ",")} КБ`;
    }
    return `${(size / (1024 * 1024)).toFixed(1).replace(".", ",")} МиБ`;
  }

  function lineNumber(value) {
    return Number.isInteger(value) ? String(value) : "—";
  }

  function locationLabel(value) {
    if (!value) return "Не указано";
    return LOCATION_LABELS[value] || String(value);
  }

  function fieldLabel(value) {
    if (!value) return "—";
    const label = FIELD_LABELS[value];
    return label ? `${label} (${value})` : String(value);
  }

  function extractError(data, fallback) {
    if (data && typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (data && Array.isArray(data.detail)) {
      const parts = data.detail
        .map((item) => (item && typeof item.msg === "string" ? item.msg : ""))
        .filter(Boolean);
      if (parts.length) return parts.join("; ");
    }
    return fallback;
  }

  function isAiSelected() {
    return Boolean(state.aiConfig.enabled && els.useAi && els.useAi.checked);
  }

  function updateAiUi() {
    const config = state.aiConfig;
    if (!config.enabled) els.useAi.checked = false;
    els.useAi.disabled = state.busy || !config.enabled;
    const selected = isAiSelected();
    if (config.loaded && config.enabled) {
      els.aiReason.textContent = selected
        ? "При запуске данные будут переданы в Ollama Cloud."
        : "Сейчас выбрана только локальная сверка. Данные остаются на этом компьютере.";
      els.aiDataTitle.textContent = selected
        ? "При запуске сервис отправит артикул (SKU), материал, цвет, размеры, количество в упаковке, заголовок и описание."
        : "Если включить ИИ, сервис отправит в облако артикул (SKU), материал, цвет, размеры, количество в упаковке, заголовок и описание.";
      els.aiLimitNote.textContent = `Только учебные данные. До ${config.limit} совпавших артикулов за запуск, один запрос на каждый. Без автоповторов.`;
      els.aiModelNote.textContent = config.model ? `Модель — ${config.model}` : "";
      els.aiData.hidden = false;
      els.aiToggleSub.hidden = false;
      els.calloutCloudNote.textContent = "Проверка текста через Ollama Cloud выполняется только по явному выбору и только для учебных данных. В истории сохраняются отчёты с артикулами и цитатами.";
    } else {
      els.aiReason.textContent = !config.loaded
        ? "Проверяем настройки… Пока проверка выполняется локально."
        : config.error || "Облако отключено. Данные остаются на этом компьютере.";
      els.aiDataTitle.textContent = "";
      els.aiLimitNote.textContent = "";
      els.aiModelNote.textContent = "";
      els.aiData.hidden = true;
      els.aiToggleSub.hidden = true;
      els.calloutCloudNote.textContent = "В истории сохраняются отчёты с артикулами и цитатами. Исходные CSV не сохраняются.";
    }
    const report = state.view === "report" && state.currentRun;
    const cloud = report ? Boolean(report.ai) : selected;
    els.headerModePill.textContent = cloud ? "Правила + ИИ" : "Только правила";
    els.headerAiNote.textContent = cloud ? "Ollama Cloud" : "Без ИИ";
  }

  async function loadConfig() {
    try {
      const response = await fetch("/api/config", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data || typeof data !== "object") {
        throw new Error("config");
      }
      const limit = Number.isInteger(data.limit) && data.limit > 0 ? data.limit : 6;
      state.aiConfig = {
        loaded: true,
        enabled: data.ai_enabled === true,
        model: typeof data.model === "string" ? data.model : "",
        limit,
        error: "",
      };
    } catch (error) {
      state.aiConfig = {
        loaded: true,
        enabled: false,
        model: "",
        limit: 6,
        error: "Не удалось получить настройки ИИ. Данные остаются на этом компьютере.",
      };
    }
    updateAiUi();
  }

  function setFormProgress(visible, text) {
    els.formProgress.hidden = !visible;
    if (text) els.formProgressText.textContent = text;
  }

  function getRunAi(run) {
    const ai = run && typeof run.ai === "object" && run.ai ? run.ai : null;
    if (!ai) return null;
    return {
      model: typeof ai.model === "string" ? ai.model : "",
      results: Array.isArray(ai.results) ? ai.results : [],
    };
  }

  function aiResultForSku(ai, sku) {
    if (!ai) return null;
    const found = ai.results.find(
      (item) => item && typeof item === "object" && item.sku === sku
    );
    if (!found) {
      return { status: "missing", message: "Нет результата проверки ИИ" };
    }
    const status = ["ok", "error", "skipped"].includes(found.status)
      ? found.status
      : "missing";
    return {
      status,
      message: typeof found.message === "string" ? found.message : "",
    };
  }

  function aiStatusLabel(status) {
    if (status === "ok") return "ИИ: проверено";
    if (status === "error") return "ИИ: ошибка";
    if (status === "skipped") return "ИИ: пропущено";
    return "ИИ: нет результата";
  }

  function renderAiPanel(run) {
    const ai = getRunAi(run);
    els.aiWarningsList.replaceChildren();
    els.aiPanel.hidden = !ai;
    if (!ai) return;

    const warnings = [];
    run.cards.forEach(({sku}) => {
      const result = aiResultForSku(ai, sku);
      if (result.status !== "ok") warnings.push({sku, ...result});
    });
    const checked = run.cards.length - warnings.length;
    els.aiCoverage.textContent = `Проверено ИИ: ${checked} из ${run.cards.length}`;
    const count = run.cards.flatMap(c => c.issues).filter(i => i.method === "ai").length;
    els.aiModeLine.textContent = `Подсказок ИИ для ручной сверки: ${count}. Проверены заголовки и описания только у отмеченных артикулов.`;
    els.aiWarnings.hidden = !warnings.length;
    if (warnings.length) {
      els.aiWarningsTitle.textContent = "Для этих артикулов доступны только результаты правил. Проверьте текст вручную.";
      for (const {sku,message} of warnings) {
        els.aiWarningsList.append(element("li", "ai-warning-item", `${sku} — ${message}`));
      }
    }
  }

  function setView(view) {
    state.view = view;
    els.formView.hidden = view !== "form";
    els.reportView.hidden = view !== "report";
    updateAiUi();
  }

  function hideFormError() {
    els.formError.hidden = true;
    els.formErrorText.textContent = "";
  }

  function showFormError(message) {
    els.formErrorText.textContent = message;
    els.formError.hidden = false;
    els.formError.scrollIntoView({block: "center"});
  }

  function hideReportError() {
    els.reportError.hidden = true;
    els.reportErrorText.textContent = "";
  }

  function showReportError(message) {
    els.reportLoading.hidden = true;
    els.reportContent.hidden = true;
    els.reportErrorText.textContent = message;
    els.reportError.hidden = false;
  }

  function hideDownloadError() {
    els.downloadError.hidden = true;
    els.downloadError.textContent = "";
  }

  function showDownloadError(message) {
    els.downloadError.textContent = message;
    els.downloadError.hidden = false;
  }

  function setDownloadBusy(busy) {
    els.downloadXlsxBtn.disabled = busy;
    els.downloadXlsxBtn.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function resetDownloadState() {
    state.downloadToken += 1;
    if (state.downloadAbort) {
      state.downloadAbort.abort();
      state.downloadAbort = null;
    }
    setDownloadBusy(false);
    hideDownloadError();
  }

  function clearInvalidFields() {
    [els.supplierField, els.cardsField].forEach((field) => {
      field.classList.remove("is-invalid");
    });
    [els.supplierInput, els.cardsInput].forEach((input) => {
      input.removeAttribute("aria-invalid");
    });
  }

  function markInvalid(field, input) {
    field.classList.add("is-invalid");
    input.setAttribute("aria-invalid", "true");
  }

  function updateFileSelection(input, target) {
    const file = input.files && input.files[0];
    if (!file) {
      target.textContent = "Файл не выбран";
      target.classList.remove("has-file");
      return;
    }
    target.textContent = `Выбран файл: ${file.name} · ${formatBytes(file.size)}`;
    target.classList.add("has-file");
  }

  function setBusy(busy, action) {
    state.busy = busy;
    els.supplierInput.disabled = busy;
    els.cardsInput.disabled = busy;
    els.checkBtn.disabled = busy;
    els.demoBtn.disabled = busy;
    els.newCheckBtn.disabled = busy;
    els.refreshHistoryBtn.disabled = busy;
    els.checkForm.setAttribute("aria-busy", busy ? "true" : "false");
    els.checkBtnLabel.textContent = busy && action === "check" ? "Проверяем…" : "Проверить";
    els.demoBtnLabel.textContent = busy && action === "demo" ? "Запускаем…" : "Запустить демо";
    els.historyList.querySelectorAll("button").forEach((button) => {
      button.disabled = busy;
    });
    updateAiUi();
  }

  function renderHistory(statusText) {
    els.historyList.replaceChildren();
    if (statusText !== undefined) {
      els.historyStatus.textContent = statusText;
    } else if (state.runs.length === 0) {
      els.historyStatus.textContent = "Запусков пока нет. Запустите первую проверку.";
    } else {
      els.historyStatus.textContent = `Сохранено запусков: ${state.runs.length}`;
    }

    const fragment = document.createDocumentFragment();
    state.runs.forEach((run) => {
      if (!run || typeof run.id === "undefined") return;
      const issuesCount = Number(run.summary && run.summary.issues) || 0;
      const button = element("button", "history-item");
      button.type = "button";
      button.disabled = state.busy;
      button.setAttribute(
        "aria-label",
        `Открыть запуск № ${run.id} от ${formatDateTime(run.created_at)}, ${issuesCount} ${plural(issuesCount, ["замечание", "замечания", "замечаний"])}`
      );
      if (run.id === state.selectedRunId) {
        button.classList.add("is-active");
        button.setAttribute("aria-current", "true");
      }

      const top = element("span", "history-top");
      top.append(
        element("span", "history-num", `№ ${run.id}`),
        element("span", "history-date", formatDateTime(run.created_at))
      );
      const issues = element(
        "span",
        `history-issues${issuesCount > 0 ? " has-issues" : ""}`,
        `${issuesCount} ${plural(issuesCount, ["замечание", "замечания", "замечаний"])}`
      );
      const aiModel = typeof run.ai_model === "string" && run.ai_model.trim()
        ? run.ai_model.trim()
        : "";
      const mode = aiModel
        ? element("span", "history-mode history-mode-ai", "Правила + ИИ")
        : element("span", "history-mode", "Только правила");
      button.append(top, issues, mode);
      button.addEventListener("click", () => {
        void openRun(run.id);
      });
      fragment.append(button);
    });
    els.historyList.append(fragment);
  }

  async function loadHistory() {
    const token = ++state.historyToken;
    if (state.historyAbort) state.historyAbort.abort();
    const controller = new AbortController();
    state.historyAbort = controller;
    els.refreshHistoryBtn.classList.add("is-spinning");
    if (state.runs.length === 0) {
      els.historyStatus.textContent = "Загрузка истории…";
    }

    try {
      const response = await fetch("/api/runs", {
        headers: { Accept: "application/json" },
        signal: controller.signal,
        cache: "no-store",
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(extractError(data, `Не удалось загрузить историю (${response.status}).`));
      }
      if (token !== state.historyToken) return;
      state.runs = Array.isArray(data) ? data : [];
      renderHistory();
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (token !== state.historyToken) return;
      const message = error && error.message
        ? error.message
        : "Не удалось загрузить историю запусков.";
      if (state.runs.length > 0) {
        renderHistory("Не удалось обновить историю. Показаны последние загруженные запуски.");
      } else {
        els.historyList.replaceChildren();
        els.historyStatus.textContent = message;
      }
    } finally {
      if (token === state.historyToken) {
        els.refreshHistoryBtn.classList.remove("is-spinning");
      }
    }
  }

  function createStatusBadge(status) {
    const safeStatus = STATUS_LABELS[status] ? status : "review";
    const label = STATUS_LABELS[status] || (status ? String(status) : "Замечание");
    return element("span", `status status-${safeStatus}`, label);
  }

  function createValueBox(label, value, extraClass) {
    const box = element("div", `value-box${extraClass ? ` ${extraClass}` : ""}`);
    box.append(
      element("span", "value-label", label),
      element("span", "value-text", value)
    );
    return box;
  }

  function appendMeta(list, label, value, wide) {
    const item = element("div", `meta-item${wide ? " meta-wide" : ""}`);
    item.append(
      element("dt", "meta-label", label),
      element("dd", "meta-value", value)
    );
    list.append(item);
  }

  function createIssueElement(issue, card) {
    const safeStatus = STATUS_LABELS[issue.status] ? issue.status : "review";
    const isAi = issue.method === "ai";
    const wrapper = element(
      "section",
      `issue issue-${safeStatus}${isAi ? " issue-ai" : " issue-rules"}`
    );

    const head = element("div", "issue-head");
    head.append(
      createStatusBadge(issue.status),
      element("span", "issue-field", fieldLabel(issue.field)),
      element(
        "span",
        `issue-method${isAi ? " issue-method-ai" : ""}`,
        isAi ? "Подсказка ИИ · ручная сверка" : "Замечание правил"
      )
    );
    wrapper.append(head);

    const quote = element("blockquote", "issue-quote");
    const quoteLabel = element(
      "span",
      "quote-label",
      issue.quote ? `Цитата · ${locationLabel(issue.location)}` : "Цитата отсутствует"
    );
    let quoteText;
    if (issue.quote) {
      quoteText = `«${issue.quote}»`;
    } else if (issue.location) {
      quoteText = "Подходящий фрагмент не найден.";
    } else {
      quoteText = "Подписанный пункт в карточке не найден.";
    }
    quote.append(quoteLabel, element("p", "quote-text", quoteText));
    wrapper.append(quote);

    const values = element("div", "issue-values");
    values.append(
      createValueBox("Поставщик", issue.source || "—"),
      createValueBox("Карточка", issue.card || "—"),
      createValueBox("Что сделать", issue.action || "—", "action")
    );
    wrapper.append(values);

    const meta = element("dl", "issue-meta");
    appendMeta(
      meta,
      "Строки",
      `Поставщик: ${lineNumber(card.supplier_line)} · Карточка: ${lineNumber(card.card_line)}`
    );
    appendMeta(meta, "Объяснение", issue.reason || "—", true);
    wrapper.append(meta);

    return wrapper;
  }

  function createCardElement(card, index, issues) {
    const item = element("article", "card-item");
    const detailsId = `card-details-${index}`;
    const isOpen = state.expanded.has(index);
    const ai = getRunAi(state.currentRun);
    const aiResult = ai ? aiResultForSku(ai, card.sku) : null;
    const aiOk = aiResult && aiResult.status === "ok";
    if (isOpen) item.classList.add("is-open");

    const toggle = element("button", "card-toggle");
    toggle.type = "button";
    toggle.id = `card-toggle-${index}`;
    toggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
    toggle.setAttribute("aria-controls", detailsId);

    const main = element("span", "card-main");
    const metaParts = [
      Number.isInteger(card.supplier_line)
        ? `Строка поставщика: ${card.supplier_line}`
        : "Строка поставщика: —",
      Number.isInteger(card.card_line)
        ? `Строка карточки: ${card.card_line}`
        : "Строка карточки: —",
    ];
    main.append(
      element("span", "card-sku", card.sku || "Без артикула"),
      element("span", "card-meta", metaParts.join(" · "))
    );

    const statuses = element("span", "card-statuses");
    if (issues.length === 0) {
      if (aiResult && !aiOk) {
        statuses.append(
          element("span", "status status-insufficient_data", "Правила: без замечаний")
        );
      } else {
        statuses.append(createStatusBadge("clean"));
      }
    } else {
      const seen = new Set();
      issues.forEach((issue) => {
        const status = issue && STATUS_LABELS[issue.status] ? issue.status : "review";
        if (seen.has(status)) return;
        seen.add(status);
        statuses.append(createStatusBadge(status));
      });
    }
    if (aiResult) {
      const aiSafe = ["ok", "error", "skipped"].includes(aiResult.status)
        ? aiResult.status
        : "missing";
      statuses.append(
        element(
          "span",
          `ai-state ai-state-${aiSafe}`,
          aiStatusLabel(aiResult.status)
        )
      );
    }

    const chevron = createIcon("chevron", 18);
    chevron.classList.add("card-chevron");
    toggle.append(main, statuses, chevron);

    const details = element("div", "card-details");
    details.id = detailsId;
    details.hidden = !isOpen;

    if (issues.length === 0) {
      const clean = element("div", "card-clean");
      let cleanText =
        "Замечаний по правилам нет. Обязательные характеристики совпадают с данными поставщика.";
      if (aiResult) {
        cleanText = aiOk
          ? "Замечаний по правилам и проверке ИИ нет. Обязательные характеристики совпадают с данными поставщика."
          : "Замечаний по правилам нет, но проверка ИИ не завершена — требуется ручная сверка.";
      }
      clean.append(createIcon("checkCircle", 18), element("span", "", cleanText));
      details.append(clean);
    } else {
      const issuesWrap = element("div", "issues");
      issues.forEach((issue) => {
        issuesWrap.append(createIssueElement(issue || {}, card));
      });
      details.append(issuesWrap);
    }

    if (aiResult) {
      const aiSafe = ["ok", "error", "skipped"].includes(aiResult.status)
        ? aiResult.status
        : "missing";
      const note = element("div", `ai-card-result ai-card-result-${aiSafe}`);
      const text = aiResult.message || aiStatusLabel(aiResult.status);
      note.append(
        element("span", "ai-result-label", "Проверка ИИ"),
        element("span", "ai-result-text", text)
      );
      details.append(note);
    }

    toggle.addEventListener("click", () => {
      const willOpen = !state.expanded.has(index);
      if (willOpen) {
        state.expanded.add(index);
      } else {
        state.expanded.delete(index);
      }
      item.classList.toggle("is-open", willOpen);
      toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
      details.hidden = !willOpen;
    });

    item.append(toggle, details);
    return item;
  }

  function renderCards() {
    const run = state.currentRun;
    if (!run) return;
    const cards = Array.isArray(run.cards) ? run.cards : [];
    const query = state.search.trim().toLowerCase();
    const filter = state.statusFilter;
    const ai = getRunAi(run);
    const filtered = [];

    cards.forEach((card, index) => {
      const safeCard = card || {};
      const issues = Array.isArray(safeCard.issues) ? safeCard.issues : [];
      const sku = typeof safeCard.sku === "string" ? safeCard.sku : "";
      if (query && !sku.toLowerCase().includes(query)) return;
      if (filter === "clean") {
        if (issues.length !== 0) return;
        if (ai) {
          const result = aiResultForSku(ai, sku);
          if (!result || result.status !== "ok") return;
        }
      } else if (filter === "issues") {
        if (issues.length === 0) return;
      } else if (filter !== "all") {
        if (!issues.some((issue) => issue && issue.status === filter)) return;
      }
      filtered.push({ card: safeCard, index, issues });
    });

    els.cardsCount.textContent = `Показано ${filtered.length} из ${cards.length}`;
    els.cardsList.replaceChildren();
    els.noMatches.hidden = filtered.length !== 0;
    if (filtered.length === 0) return;

    const fragment = document.createDocumentFragment();
    filtered.forEach(({ card, index, issues }) => {
      fragment.append(createCardElement(card, index, issues));
    });
    els.cardsList.append(fragment);
  }

  function prepareReport(run) {
    state.search = "";
    state.statusFilter = "all";
    els.skuSearch.value = "";
    els.statusFilter.value = "all";
    const cards = Array.isArray(run.cards) ? run.cards : [];
    const firstProblem = cards.findIndex(
      (card) => card && Array.isArray(card.issues) && card.issues.length > 0
    );
    state.expanded = new Set(firstProblem >= 0 ? [firstProblem] : []);
  }

  function isCurrentRun(runId) {
    return Boolean(
      state.view === "report" &&
      state.currentRun &&
      state.currentRun.id === runId &&
      state.selectedRunId === runId &&
      !els.reportContent.hidden
    );
  }

  function saveBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.rel = "noopener";
    link.style.display = "none";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function downloadReport() {
    const run = state.currentRun;
    if (!run || !isCurrentRun(run.id)) return;
    const runId = run.id;
    const token = ++state.downloadToken;
    if (state.downloadAbort) state.downloadAbort.abort();
    const controller = new AbortController();
    state.downloadAbort = controller;
    hideDownloadError();
    setDownloadBusy(true);

    try {
      const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/xlsx`, {
        headers: {
          Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        },
        signal: controller.signal,
        cache: "no-store",
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(
          extractError(data, `Не удалось скачать отчёт (${response.status}).`)
        );
      }
      const blob = await response.blob();
      if (token !== state.downloadToken || !isCurrentRun(runId)) return;
      saveBlob(blob, `CatalogGuard-${runId}.xlsx`);
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (token !== state.downloadToken || !isCurrentRun(runId)) return;
      showDownloadError(
        error && error.message ? error.message : "Не удалось скачать отчёт."
      );
    } finally {
      if (token === state.downloadToken) {
        state.downloadAbort = null;
        setDownloadBusy(false);
      }
    }
  }

  function renderReport(run) {
    hideReportError();
    hideDownloadError();
    els.reportLoading.hidden = true;
    els.reportContent.hidden = false;
    setView("report");
    const summary = run.summary || {};
    els.reportTitle.textContent = `Запуск № ${run.id}`;
    els.reportDate.textContent = `Создан ${formatDateTime(run.created_at)}`;
    els.statChecked.textContent = String(summary.cards_checked ?? 0);
    els.statWithIssues.textContent = String(summary.cards_with_issues ?? 0);
    els.statIssues.textContent = String(summary.issues ?? 0);
    const ai = getRunAi(run);
    if (ai) {
      els.reportModePill.textContent = "Правила + ИИ";
      els.reportAiNote.textContent = `Модель: ${ai.model || "не указана"}`;
    } else {
      els.reportModePill.textContent = "Только правила";
      els.reportAiNote.textContent = "ИИ не использовался";
    }
    renderAiPanel(run);
    renderCards();
    els.reportTitle.tabIndex = -1;
    els.reportTitle.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }

  function showReportLoading() {
    hideReportError();
    setView("report");
    els.reportContent.hidden = true;
    els.reportLoading.hidden = false;
  }

  function resetFilters(focusSearch) {
    state.search = "";
    state.statusFilter = "all";
    els.skuSearch.value = "";
    els.statusFilter.value = "all";
    renderCards();
    if (focusSearch) els.skuSearch.focus();
  }

  async function openRun(runId) {
    if (state.busy) return;
    const token = ++state.requestToken;
    if (state.runAbort) state.runAbort.abort();
    const controller = new AbortController();
    state.runAbort = controller;
    resetDownloadState();

    state.selectedRunId = runId;
    state.currentRun = null;
    state.search = "";
    state.statusFilter = "all";
    state.expanded = new Set();
    els.skuSearch.value = "";
    els.statusFilter.value = "all";
    els.useAi.checked = false;
    updateAiUi();
    renderHistory();
    showReportLoading();

    try {
      const response = await fetch(`/api/runs/${encodeURIComponent(runId)}`, {
        headers: { Accept: "application/json" },
        signal: controller.signal,
        cache: "no-store",
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(extractError(data, `Не удалось открыть отчёт (${response.status}).`));
      }
      if (token !== state.requestToken) return;
      state.currentRun = data;
      prepareReport(data);
      renderReport(data);
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (token !== state.requestToken) return;
      state.currentRun = null;
      state.selectedRunId = null;
      els.reportLoading.hidden = true;
      els.reportContent.hidden = true;
      showReportError(
        error && error.message ? error.message : "Не удалось открыть отчёт."
      );
      renderHistory();
    }
  }

  async function submitCheck(event) {
    event.preventDefault();
    if (state.busy) return;
    hideFormError();
    clearInvalidFields();

    const supplierFile = els.supplierInput.files && els.supplierInput.files[0];
    const cardsFile = els.cardsInput.files && els.cardsInput.files[0];
    const errors = [];
    let firstInvalid = null;

    if (!supplierFile) {
      errors.push("выберите CSV поставщика");
      markInvalid(els.supplierField, els.supplierInput);
      firstInvalid = firstInvalid || els.supplierInput;
    } else if (supplierFile.size > MAX_BYTES) {
      errors.push(`файл «${supplierFile.name}» превышает лимит 1 МиБ`);
      markInvalid(els.supplierField, els.supplierInput);
      firstInvalid = firstInvalid || els.supplierInput;
    }

    if (!cardsFile) {
      errors.push("выберите CSV карточек");
      markInvalid(els.cardsField, els.cardsInput);
      firstInvalid = firstInvalid || els.cardsInput;
    } else if (cardsFile.size > MAX_BYTES) {
      errors.push(`файл «${cardsFile.name}» превышает лимит 1 МиБ`);
      markInvalid(els.cardsField, els.cardsInput);
      firstInvalid = firstInvalid || els.cardsInput;
    }

    if (errors.length > 0) {
      showFormError(`Не удалось запустить проверку: ${errors.join("; ")}.`);
      if (firstInvalid) firstInvalid.focus();
      return;
    }

    const useAi = isAiSelected();
    const token = ++state.requestToken;
    if (state.runAbort) state.runAbort.abort();
    resetDownloadState();
    state.currentRun = null;
    state.selectedRunId = null;
    renderHistory();
    setBusy(true, "check");
    setFormProgress(
      true,
      useAi
        ? "Проверяем карточки и запрашиваем проверку текста через ИИ… Это может занять время."
        : "Проверяем карточки…"
    );

    const formData = new FormData();
    formData.append("supplier", supplierFile, supplierFile.name);
    formData.append("cards", cardsFile, cardsFile.name);
    const headers = { Accept: "application/json" };
    if (useAi) headers["X-CatalogGuard-AI"] = "1";
    let succeeded = false;

    try {
      const response = await fetch("/api/check", {
        method: "POST",
        body: formData,
        headers,
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          extractError(data, `Не удалось выполнить проверку (${response.status}).`)
        );
      }
      if (token !== state.requestToken) return;
      state.currentRun = data;
      state.selectedRunId = data.id;
      prepareReport(data);
      renderReport(data);
      succeeded = true;
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (token !== state.requestToken) return;
      state.currentRun = null;
      state.selectedRunId = null;
      els.reportContent.hidden = true;
      els.reportLoading.hidden = true;
      setView("form");
      showFormError(
        error && error.message ? error.message : "Не удалось выполнить проверку."
      );
    } finally {
      setFormProgress(false);
      setBusy(false);
      if (succeeded) void loadHistory();
    }
  }

  async function runDemo() {
    if (state.busy) return;
    hideFormError();
    clearInvalidFields();

    const useAi = isAiSelected();
    const token = ++state.requestToken;
    if (state.runAbort) state.runAbort.abort();
    resetDownloadState();
    state.currentRun = null;
    state.selectedRunId = null;
    renderHistory();
    setBusy(true, "demo");
    setFormProgress(
      true,
      useAi
        ? "Запускаем демо и запрашиваем проверку текста через ИИ… Это может занять время."
        : "Запускаем демо…"
    );
    const headers = { Accept: "application/json" };
    if (useAi) headers["X-CatalogGuard-AI"] = "1";
    let succeeded = false;

    try {
      const response = await fetch("/api/demo", {
        method: "POST",
        headers,
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(extractError(data, `Не удалось запустить демо (${response.status}).`));
      }
      if (token !== state.requestToken) return;
      state.currentRun = data;
      state.selectedRunId = data.id;
      prepareReport(data);
      renderReport(data);
      succeeded = true;
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (token !== state.requestToken) return;
      state.currentRun = null;
      state.selectedRunId = null;
      els.reportContent.hidden = true;
      els.reportLoading.hidden = true;
      setView("form");
      showFormError(error && error.message ? error.message : "Не удалось запустить демо.");
    } finally {
      setFormProgress(false);
      setBusy(false);
      if (succeeded) void loadHistory();
    }
  }

  function showForm() {
    if (state.busy) return;
    window.scrollTo(0, 0);
    state.requestToken += 1;
    if (state.runAbort) {
      state.runAbort.abort();
      state.runAbort = null;
    }
    resetDownloadState();
    state.currentRun = null;
    state.selectedRunId = null;
    state.search = "";
    state.statusFilter = "all";
    state.expanded = new Set();

    els.skuSearch.value = "";
    els.statusFilter.value = "all";
    els.cardsList.replaceChildren();
    els.cardsCount.textContent = "";
    els.noMatches.hidden = true;
    els.reportContent.hidden = true;
    els.reportLoading.hidden = true;
    hideReportError();
    hideFormError();
    clearInvalidFields();

    els.checkForm.reset();
    els.useAi.checked = false;
    setFormProgress(false);
    updateFileSelection(els.supplierInput, els.supplierChosen);
    updateFileSelection(els.cardsInput, els.cardsChosen);
    updateAiUi();

    renderHistory();
    setView("form");
  }

  function bindEvents() {
    els.checkForm.addEventListener("submit", submitCheck);
    els.demoBtn.addEventListener("click", () => {
      void runDemo();
    });
    els.newCheckBtn.addEventListener("click", showForm);
    els.brandLink.addEventListener("click", (event) => {
      event.preventDefault();
      showForm();
    });
    els.refreshHistoryBtn.addEventListener("click", () => {
      void loadHistory();
    });
    els.downloadXlsxBtn.addEventListener("click", () => {
      void downloadReport();
    });

    els.supplierInput.addEventListener("change", () => {
      updateFileSelection(els.supplierInput, els.supplierChosen);
      els.supplierField.classList.remove("is-invalid");
      els.supplierInput.removeAttribute("aria-invalid");
      if (!els.formError.hidden) hideFormError();
    });
    els.cardsInput.addEventListener("change", () => {
      updateFileSelection(els.cardsInput, els.cardsChosen);
      els.cardsField.classList.remove("is-invalid");
      els.cardsInput.removeAttribute("aria-invalid");
      if (!els.formError.hidden) hideFormError();
    });

    els.useAi.addEventListener("change", () => {
      updateAiUi();
      if (!els.formError.hidden) hideFormError();
    });

    els.skuSearch.addEventListener("input", () => {
      state.search = els.skuSearch.value;
      renderCards();
    });
    els.statusFilter.addEventListener("change", () => {
      state.statusFilter = els.statusFilter.value;
      renderCards();
    });
    els.resetFiltersBtn.addEventListener("click", () => {
      resetFilters(true);
    });
    els.noMatchesResetBtn.addEventListener("click", () => {
      resetFilters(true);
    });
  }

  function init() {
    [
      "brandLink",
      "headerModePill",
      "headerAiNote",
      "newCheckBtn",
      "refreshHistoryBtn",
      "historyStatus",
      "historyList",
      "formView",
      "reportView",
      "formError",
      "formErrorText",
      "checkForm",
      "supplierField",
      "cardsField",
      "supplierInput",
      "cardsInput",
      "supplierChosen",
      "cardsChosen",
      "useAi",
      "aiReason",
      "aiData",
      "aiDataTitle",
      "aiLimitNote",
      "aiModelNote",
      "aiToggleSub",
      "calloutCloudNote",
      "formProgress",
      "formProgressText",
      "checkBtn",
      "checkBtnLabel",
      "demoBtn",
      "demoBtnLabel",
      "reportError",
      "reportErrorText",
      "reportLoading",
      "reportContent",
      "reportTitle",
      "reportDate",
      "reportModePill",
      "reportAiNote",
      "aiPanel",
      "aiCoverage",
      "aiModeLine",
      "aiWarnings",
      "aiWarningsTitle",
      "aiWarningsList",
      "downloadXlsxBtn",
      "downloadError",
      "statChecked",
      "statWithIssues",
      "statIssues",
      "skuSearch",
      "statusFilter",
      "resetFiltersBtn",
      "cardsCount",
      "cardsList",
      "noMatches",
      "noMatchesResetBtn",
    ].forEach((id) => {
      els[id] = document.getElementById(id);
    });

    els.useAi.checked = false;
    bindEvents();
    setView("form");
    renderHistory();
    updateAiUi();
    void loadConfig();
    void loadHistory();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
