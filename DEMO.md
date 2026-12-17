# CatalogGuard · Демонстрация / Walkthrough

[Русская инструкция](README.ru.md) · [English instructions](README.md) · [Журнал проверок / Test record](ACCEPTANCE.md)

Снимки сделаны в одном проходе с учебными данными на версии `4dcf2b1`. При подготовке комплекта код приложения не менялся.

These screenshots follow one run on synthetic data. The application code is unchanged since the recorded run.

## 1. Загрузить таблицы / Upload the files

Выберите [поставщика](demo/supplier.csv) слева и [карточки A](demo/cards.csv) справа. Нажмите **«Проверить»**. Клавиша Tab переводит фокус на кнопку, Enter запускает сверку.

Choose the supplier CSV on the left and listings A on the right. **Проверить** starts the check. The green outline shows keyboard focus.

![Выбраны два CSV, фокус на кнопке проверки / Both files selected and Check focused](docs/screens/stage07/focus.png)

## 2. Найти расхождение / Inspect a finding

Укажите `ORG-003` в поиске. Поставщик указывает одну штуку в строке 4. Четвёртый пункт карточки из строки 2 обещает две. Общие итоги — шесть товаров и пять замечаний.

Search for `ORG-003`. Supplier row 4 says one unit, while listing row 2 promises two in its fourth bullet. One SKU is visible. The totals still cover all six listings and five findings.

![Цитата и данные поставщика / Quotation and supplier evidence](docs/screens/stage07/A-filtered.png)

## 3. Проверить Excel / Check the workbook

Нажмите **«Скачать весь отчёт»**, оставив поиск активным. Ниже показан предпросмотр исходной книги A в LibreOffice Calc 26.8. Время в сводке указано в UTC, в браузере — местное.

Select **Скачать весь отчёт** (Download full report) with the filter active. These are print previews of the actual XLSX from run A opened in LibreOffice Calc 26.8. The summary uses UTC and the browser uses local time.

**[Сводка / Summary](docs/screens/stage07/xlsx-summary.png)** — проверка № 1 без ИИ, три противоречия, один пропуск, одно неподтверждённое обещание.

Run 1 used local rules and found three conflicts, one omission and one unsupported claim.

**Карточки / Listings.** Включены все шесть артикулов, в том числе CG-001 без замечаний.

All six SKUs are present, including CG-001 with no findings.

![Шесть карточек в книге A / All six listings in the exported workbook](docs/screens/stage07/xlsx-cards.png)

**Замечания / Findings.** В первой строке данных — ORG-003, значения 1 и 2, цитата, действие и номера строк. Откройте изображение для просмотра в полном размере.

The first record shows ORG-003, both quantities, the source quote, suggested action and row numbers. Open the image at full size for details.

[![Пять замечаний / Five findings](docs/screens/stage07/xlsx-issues.png)](docs/screens/stage07/xlsx-issues.png)

## 4. Проверить исправление / Verify the correction

Нажмите **«Новая проверка»** и загрузите того же поставщика вместе с [карточками B](demo/cards-B.csv). В них исправлено только количество ORG-003. Теперь у этого товара нет замечаний. Четыре остальных замечания остались. Из истории можно открыть первую проверку.

Select **Новая проверка** (New check) and use the same supplier file with listings B. Only the quantity for ORG-003 changed. That SKU is now clear. The other four findings remain, and the original run is still in the history.

![Исправление ORG-003 и две записи истории / Corrected quantity and both runs](docs/screens/stage07/B-filtered.png)

## 5. Проверить улучшения / Review the fixes

- **Ошибка импорта / File error.** Для повтора в duplicate.csv сообщение теперь называет выбранный файл и обе строки. The error now identifies the selected file and both duplicate rows. [До / Before](docs/screens/stage07/original-cards.png) → [После / After](docs/screens/stage07/fixed-cards.png).
- **Облачный режим / Cloud mode.** При отключённом ИИ форма явно сообщает о локальной обработке. With AI disabled, the form explains that processing stays on this computer. [До / Before](docs/screens/stage07/original-disabled.png) → [После / After](docs/screens/stage07/fixed-disabled.png).
- [Мобильный экран / Mobile view](docs/screens/stage07/mobile.png) · [Сбой API на имитации / Simulated API failures](docs/screens/stage07/simulated-errors.png) · [Подробности изменений / Fix details](docs/changes-07.md).
