# Nilai Wajar

A personal research app for Indonesian stocks: fair value, snowflake scores and quality ratings.
It runs free on GitHub Pages and updates itself with GitHub Actions.

**Created by Vito Muhammad**

Live app: https://rgt88.github.io/nilai-wajar/

## Set it up (works from a phone browser)

Use github.com in your browser, not the GitHub app, because the app cannot do every step.
You need a free GitHub account and two files: `nilai-wajar.zip` and `update_data.yml`.

### 1. Create the repository
1. Open <https://github.com/new>.
2. Repository name: `nilai-wajar`.
3. Choose **Public**. Free accounts can only use GitHub Pages with public repositories.
4. Turn on **Add README**, then press **Create repository**.

### 2. Upload the zip
1. In the repository, choose **Add file** (or **+**), then **Upload files**.
2. Pick `nilai-wajar.zip`. Do not unzip it. The first run unpacks it for you.
3. Press **Commit changes**.

### 3. Allow Actions to save data
1. Go to **Settings → Actions → General**.
2. Under **Workflow permissions**, choose **Read and write permissions**, then **Save**.

### 4. Turn on GitHub Pages
1. Go to **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **GitHub Actions**.

Do not choose "Deploy from a branch". Data saved by a workflow does not trigger that kind of
publishing, so the site would stay on old numbers.

### 5. Add the workflow (this starts the first run)
1. Go back to the **Code** tab and choose **Add file → Create new file**.
2. Type this exact name, including the first dot: `.github/workflows/update_data.yml`
3. Paste the whole content of `update_data.yml`.
4. Press **Commit changes**.

Open the **Actions** tab. The first run takes a few minutes, longer if Yahoo slows it down. When both jobs are green, your app is at:

    https://YOUR-USERNAME.github.io/nilai-wajar/

### 6. Put it on your home screen
- **iPhone (Safari):** Share button → **Add to Home Screen** → **Add**.
- **Android (Chrome):** ⋮ menu → **Add to Home screen** → **Install**.

It opens full screen like an app, and shows the last saved data when you are offline.

## When it updates

| Time (WIB, Monday to Friday) | What |
|---|---|
| 10:17 and 14:47 | Prices only |
| 16:37 | Prices, financial statements, all valuations |

GitHub sometimes starts scheduled runs late. To update by hand:
**Actions → Update data and deploy → Run workflow**.

## Change the stock list

The list has 127 stocks: the Kompas100 index for August 2026 to January 2027, plus 27 other companies.

`past_shares` in `tickers.json` corrects the number of shares at past year ends. After a rights issue Yahoo raises the old share counts
but not the old prices, which makes past results per share too low. Add the real counts, with a source, when a listed company has one.
The index changes every February and August.

Edit `tickers.json` on GitHub and commit. The site rebuilds itself and only downloads the new stocks.

```json
{ "ticker": "UNVR.JK", "name": "Unilever Indonesia" }
```

Optional settings for one stock:

- `"model"`: force a valuation model when Yahoo's sector is wrong.
  Use `bank`, `property`, `cyclical`, `tech` or `consumer`.
- `"ev_ebitda"`: the EV/EBITDA multiple to aim for, tech and telco only. Towers use 8 and DCII uses 18.
- `"normalise_from_year"`: ignore older years when working out mid-cycle earnings. ADRO uses 2025
  because it separated its thermal coal business (AADI) at the end of 2024.

Peer comparisons use the other stocks in your list, so keep at least three per sector.

## Manual figures and history

Yahoo has no bad-loan or CASA ratios and no published RNAV. You enter those in `manual_data.json`.
It starts with 55 figures for the six banks, from 2022 to September 2026, each with its source.

**Add a figure every quarter.** Open `manual_data.json` on GitHub, press the pencil, and add a line.
Put a comma after the line above it. Leave old lines in place, because they are the history.

```json
{"ticker": "BBCA", "metric": "npl_pct", "period": "2026-12-31", "value": 1.8, "basis": "bank", "source": "BCA FY2026 presentation", "url": "https://...", "checked": "2027-02-01"}
```

| Metric | For | Write it as |
|---|---|---|
| `npl_pct`, `casa_pct`, `nim_pct` | Banks | Percent: `1.8` means 1.8%. Add `basis`: `bank` or `consolidated` |
| `rnav_per_share` | Property | Rupiah a share. Replaces the RNAV estimate in the fair value |
| `reserve_life_years` | Mining | Years |
| `revenue`, `net_income`, `equity`, `debt`, `cash` | Any stock | Full-year correction to Yahoo, in **billions** of the reporting currency |

Use a dot for decimals here, not a comma. `period` is the last day of the quarter and `checked` is the day
you looked it up.

**A figure is rejected, and not shown, when it:**

- has no source link, or a date that is wrong or in the future
- is outside the possible range, or is not a number
- mixes bank-only and consolidated figures in one history
- conflicts with another entry for the same period and `checked` date
- jumps suspiciously from the period before, or differs more than 5% from Yahoo. If it is right, add `"confirmed": true`

Rejected entries and their reasons are at the bottom of the app and in the Actions log.
To correct a mistake, fix the line, or add a new one with a later `checked` date. GitHub keeps every earlier version.

Quarterly figures expire 200 days after the period ends. The app then says an update is due and stops using
them in scores. If the file has a typing error, the app keeps the last working copy.

**Yahoo's data is checked too.** Each stock page has a "Data checks" panel: price age, share count, balance
sheet total, sudden changes of scale, and past years that Yahoo has altered. When a serious check fails, the
fair value and stars are withheld.

**Fair value history.** `data/history.json` gets one row per stock per trading day: price, fair value, stars
and score. Past days are never rewritten. It starts on your first run, because earlier values cannot be
recreated honestly.

## Update the app to a newer zip

1. Open `.github/workflows/update_data.yml` on GitHub, press the pencil, and paste the new version. Commit.
2. Upload the new `nilai-wajar.zip` as before.

Do them in this order. Your `tickers.json`, `manual_data.json`, `history_data.json` and saved history are kept.

## Change the assumptions

Also in `tickers.json`. These move every fair value, so review them about once a quarter.

| Setting | Now | Where to check it |
|---|---|---|
| `risk_free_rate` | 0.081 | Indonesia 10-year government bond yield |
| `sovereign_default_spread` | 0.016 | Damodaran country risk table |
| `equity_risk_premium` | 0.067 | Damodaran country risk table |

The spread and premium come from the Baa2 rating row of Damodaran's January 2026 table. Check them against
Indonesia's own row and current rating. The other settings and their
meaning are at the top of `scripts/fetch_data.py`; add any of them to the `assumptions` block to override it.

## Arti setiap kolom (tab All stocks)

Di aplikasi, ketuk judul kolom untuk mengurutkan dan melihat artinya. Daftar lengkapnya ada di bawah tabel, di "Arti setiap kolom".

| Kolom | Artinya |
|---|---|
| **Stock** | Kode dan nama perusahaan. Gambar bunganya merangkum lima nilai Snowflake. |
| **Price** | Harga penutupan terakhir, dengan perubahan dari hari sebelumnya. |
| **% to fair value** | Jarak harga ke nilai wajar. +50% berarti nilai wajarnya 50% di atas harga; minus berarti harga sudah di atasnya. Bintang 5 paling murah, 1 paling mahal. |
| **Fair value** | Perkiraan nilai wajar per saham dari beberapa metode. "Rough estimate" berarti perkiraannya kasar. |
| **% to median P/E** | Perubahan harga kalau P/E kembali ke mediannya sejak 2023. Menyesatkan saat laba sedang anjlok atau melonjak. |
| **% to median P/B** | Perubahan harga kalau P/B kembali ke mediannya sejak 2023. |
| **% to median EV/EBITDA** | Perubahan harga kalau EV/EBITDA kembali ke mediannya sejak 2023. Tidak berlaku untuk bank. |
| **% to median P/S** | Perubahan harga kalau rasio harga terhadap pendapatan kembali ke mediannya sejak 2023. Tidak berlaku untuk bank. |
| **Price vs past** | Posisi harga dibanding masa lalunya, dalam SD. 0 berarti seperti biasa, minus berarti di bawah kebiasaan, dan lewat ±2 jarang terjadi. |
| **Fundamentals vs past** | Posisi valuasi (harga dibanding laba, aset, dan penjualan) terhadap kebiasaannya, dalam SD. Minus berarti lebih murah dari biasanya. |
| **Price vs results** | Skor z divergensi, sejak laporan sekitar 3 tahun lalu. Minus berarti harga tertinggal dari kinerja, plus berarti mendahului. Di antara -1 dan +1 masih gerak wajar. |
| **Layak?** | Hasil lima pertanyaan: untung nyata, untung cukup, harga masuk akal, tahan kondisi buruk, dan kinerja bertahan. Ini saringan untuk memilih apa yang dikaji, bukan saran beli. |
| **Uji kas** | Apakah laba didukung uang tunai: penerimaan pelanggan, kas operasi, dividen, pajak, bunga, piutang, dan aset yang sulit dicek. Kurang berarti laba jauh di atas kasnya, bukan bukti manipulasi. Tidak berlaku untuk bank. |
| **Business** | Arah bisnis: Improving membaik, Steady stabil, Mixed campuran, Weakening melemah. |
| **Snowflake** | Jumlah syarat yang lolos dari 30: nilai, prospek, kinerja, kesehatan keuangan, dan dividen. |
| **Moat** | Keunggulan bersaing: No tidak terlihat, Narrow ada, Wide kuat. |
| **Uncertainty** | Seberapa tidak pasti nilai wajarnya, dari Low sampai Very High. Makin tinggi, makin hati-hati. |
| **Yield** | Dividen setahun dibagi harga saham. |
| **P/E** | Harga dibagi laba per saham 12 bulan terakhir. |
| **P/B** | Harga dibagi nilai buku (modal bersih) per saham. |
| **ROE** | Laba setahun dibanding modal pemegang saham. |
| **Market cap** | Nilai seluruh saham perusahaan di bursa. |

**Cara membaca SD (standar deviasi):** 0 berarti sama dengan biasanya. Sekitar ±1 masih wajar, dan ±2 ke atas jarang terjadi.
Minus berarti di bawah kebiasaan, plus berarti di atas. Tanda "–" berarti datanya tidak ada atau tidak bisa dihitung.

**Hati-hati saat laba anjlok.** "% to median P/E" bisa sangat minus walau sahamnya tidak mahal. Untuk saham seperti itu,
lihat P/B dan P/S.

## How the numbers are made

| Group | Fair value method |
|---|---|
| Banks & financials | Justified P/B 40%, residual income 40%, own P/B history 20% |
| Property | Own P/B history 45%, RNAV proxy 35%, P/E 20% |
| Mining & energy | Mid-cycle EV/EBITDA 45%, mid-cycle P/E 30%, mid-cycle free cash flow 25% |
| Tech & telco, mature | EV/EBITDA (or sum of the parts) 50%, two-stage DCF 50% |
| Tech & telco, profitable but uneven cash flow | P/E 60%, EV/EBITDA (or sum of the parts) 40% |
| Tech & telco, early profitability | EV/Sales 60%, EV/EBITDA (or sum of the parts) 40% |
| Consumer & industrial | Two-stage DCF 45%, trailing and forward P/E 55% |

A method that cannot be calculated drops out and the others share its weight. Each stock page shows
every method, its value and its weight.

**Anomalies (the first page).** Each stock is judged twice against its own past, in standard deviations (SD):

- **Fundamentals:** P/E, P/B and EV/EBITDA against their own averages since 2023, with weights that suit the sector.
- **Price:** the distance from the average price since 2023 (40%), the distance from the 40-week average (30%) and the move
  over a year against the stock's normal movement (30%).

| Group | Rule |
|---|---|
| Low on both, or on one of them | 1.5 SD or more under its own past, and 0.6 SD further down than the typical stock |
| Far above usual | 1.5 SD or more over its own past, on either side |
| Not cheap while the market is | Fundamentals at least 1 SD higher than the typical stock |
| Multiples disagree | One multiple is 1 SD or more above usual while another is below usual |

**Direction of the business** counts up to seven measures: profit over 12 months, profit in the latest quarter, ROE, revenue,
EBITDA, cash flow and net debt (for banks: profit, latest quarter, ROE and bad loans). If a third or more point up, on balance, it is
"Improving"; a third or more down is "Weakening". It never changes the two scores.

**Track record.** Every update repeats the test: stocks that would have been flagged in the past, using only what was known
then, are followed for 26 and 52 weeks and compared with the typical stock. On 23 December 2026 the "low on both" flag had beaten
the typical stock in only 39% of cases after half a year and 32% after a year. So it finds stocks worth studying, not stocks to buy.
The test covers only stocks on today's list, leaves out dividends, overlaps in time and spans less than three years.

Two safeguards against misleading multiples:

- When profit is under half its usual level (median of the last three years), P/E is not counted, because it shoots up even
  when the share is cheap. EV/EBITDA is treated the same way. Price/sales takes over the weight of a multiple that is set aside or missing.
- The share price is scored apart from fundamentals, because it ignores whether the business grew.

The opposite case, a profit of at least twice its usual level that makes P/E look low, is only pointed out, not corrected.

It cannot follow the news by itself. Two things in `tickers.json` fill that gap, and both go out of date:

- `"hsc"`: IDX's list of stocks with high shareholding concentration. IDX reviews it often, so update it monthly.
- `"news"` on a stock: `"kind"` is `"reason"` when you found a cause and `"checked"` when you looked and found none,
  plus `"text"`, `"date"` and `"urls"`. Without it the app says "news not checked" and claims nothing more.

**Price against its own history.** Separate from the fair value, each stock page shows the price implied by its own
median P/E, P/B and EV/EBITDA, and by the mean plus or minus 1 and 2 standard deviations (SD). They use weekly prices
and the accounts that were public at the time, going back to 2023. The screener has a column for each.
A multiple is left out when losses or tiny profits make its history unusable. Banks have no EV/EBITDA.

**Rough estimates.** A fair value is marked "rough" when the methods disagree widely, only one method works, the
result is less than a third or more than three times the price, there are under 3 years of accounts, or the
company makes a loss. Rough estimates are listed last and can be hidden with a filter.

**Stars.** The bands are 0.75 / 0.90 / 1.10 / 1.25 at medium uncertainty. They are narrower at low
uncertainty (x0.8) and wider at high (x1.3) and very high (x1.6). To use the plain bands for every
stock, add `"star_uncertainty_adjustment": false` to `assumptions`.

**Layak dibeli? (worth a serious look?).** Five questions, answered in order: is the profit real, is it more than the cost of equity, is the
price fair against government bonds, can the company survive a bad year, and is it holding up. The rules and limits are at the top of
`scripts/decision.py`. Every update replays them on past Aprils and shows the result, good or bad, on the page. It is a filter for
choosing what to study, never a recommendation to buy.

**Uji kas (is the profit backed by cash?).** Seven checks per company, over all full years Yahoo has: cash received from customers
against revenue, operating cash against profit, dividends against free cash flow, tax paid against pre-tax profit, interest earned on
cash, days of receivables and stock, and book value without goodwill, intangibles, other receivables and deferred tax. The limits are in
`scripts/cash_test.py`. A warning is a question to ask, not proof of manipulation. It does not apply to banks and insurers.

**Band valuasi.** Each stock page charts P/E, P/B, EV/EBITDA, P/S and price over 3, 5 or 10 years, with the mean and 1 and 2 standard
deviations of the range on screen, and the share price that each line implies. It uses the yearly reports that were public at the
time plus the latest quarter, so between reports it can differ from services that have every quarter. P/E and P/B start in 2021
for most stocks, because older accounts are not in `history_data.json` yet; `equity` in a row there extends P/B. P/B skips a year in
which book value a share changed more than 1.5 times. Losses and a P/E over 100 are left out of the mean.

**EBITDA.** Operating profit plus depreciation, for every year and for the last 12 months, so they can be compared. Yahoo's
quick 12-month EBITDA uses another definition (it leaves out leases) and its bank revenue is after provisions, so neither is compared with
past years. For EV/EBITDA, debt and fair value, the EBITDA level is raised evenly in every period when that quick figure is higher,
because Yahoo's statements often list only part of the depreciation.

**Divergensi (price against results).** Each stock page starts with a table that compares every year with the year before. It also charts up to 10 years of price with revenue, operating EBITDA and net
income, and works out whether the price has moved with them. The formula, a worked example and answers for clients are in
[METODOLOGI.md](METODOLOGI.md) (Indonesian). The first run after installing it downloads 10 years of prices for every stock.

Yahoo gives only four years of accounts. Older years come from `history_data.json`. To add a year, copy an existing row, give the
amounts in full units, set `share_ratio` (number of shares divided by the number at the end of 2022, after splits) and name a
source with a link. Rows without a source are refused. Yahoo's own figure wins when both have the year.

## Limits worth knowing

- Yahoo Finance is free but unofficial. It can be late, wrong or blocked for a while. A stock that fails
  keeps its last good numbers and is marked.
- Yahoo has no land bank values, reserve lives, CASA or NPL ratios. RNAV is an estimate until you enter a
  published one, and SOTP is a proxy.
- Yahoo gives about four years of statements, so "mid-cycle" covers a short cycle.
- Results are a starting point for your own reading, not investment advice.
- The repository is public, so anyone can see your stock list and manual figures. Your watchlist stays on your device.

## If something goes wrong

| What you see | What to do |
|---|---|
| `deploy` job is red, "Not Found" or "Pages" in the error | Do step 4, then **Re-run all jobs** |
| `update` job is red at "Commit the data" | Do step 3, then **Re-run all jobs** |
| "Too Many Requests" in the log | Yahoo is limiting GitHub. Run it again after an hour |
| 404 on your site address | Wait a few minutes after the first green run and check the spelling |
| Many Yahoo errors for several days | Run the workflow again. It installs the newest compatible `yfinance` by itself |

## Files

    tickers.json                        stock list and assumptions (edit this)
    manual_data.json                    figures you enter by hand (edit this)
    scripts/fetch_data.py               download, valuation, scores
    history_data.json                   yearly figures before 2022, with sources
    METODOLOGI.md                       the divergence formula, for clients
    scripts/divergence.py               price against results: formula, patterns, past test
    scripts/signals.py                  price view, grouping rule and track record
    scripts/manual_data.py              checks on the manual figures
    .github/workflows/update_data.yml   schedule and publishing
    index.html  style.css  app.js       the app
    manifest.webmanifest  sw.js  icons/ home screen icon and offline mode
    vendor/                             Chart.js and the Archivo font, stored locally
    data/                               created by the workflow

To run it on a computer:

    pip install -r requirements.txt
    python scripts/fetch_data.py --mode full
    python -m http.server 8000
