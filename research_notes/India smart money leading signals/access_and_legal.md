# Data Access and Legal/Regulatory Constraints for an Individual Quant Trader in India (Indian cash equities + crypto, ₹0 data budget)

Research date: 2026-12-24. Most sources were retrieved through web search and fetch in this session. Where a figure comes only from a secondary blog, or where sources conflict, I say so. Two legal changes run through this whole note: (1) **the Income-tax Act, 2025 replaced the 1961 Act from 1 April 2026**, so the old section numbers (111A, 115BBH, 194S) have new equivalents; (2) **SEBI's retail algo framework became mandatory on 1 April 2026**.

---

## A1. Free official sources for NSE/BSE EOD prices, bhavcopy, delivery, corporate actions, deals, insider/SAST, shareholding, announcements, XBRL (and how far back)

### Takeaway
The exchanges' own daily bhavcopy archives are the best free base dataset. They are unadjusted, include every stock that traded each day, and go back more than a decade. Delivery data comes from NSE's `sec_bhavdata_full` file. NSE replaced its cash-market bhavcopy format on 8 July 2024 (UDiFF), so any loader that spans that date needs two parsers. Filings data (PIT Reg 7(2) insider disclosures, shareholding patterns under Reg 31, announcements, XBRL) can be browsed for free on the NSE and BSE corporate-filings pages. I could not verify bulk-download archives or exact start dates for most of these.

### Cited Findings
- **NSE bhavcopy archives (official):** Free EOD files from nseindia.com "going back well over a decade". The F&O file includes expired contracts, but only at daily resolution. The cash-market format changed on 8 July 2024, so a loader needs two parsers. — [INDfolio, 4 Nov 2026](https://indfolio.com/blog/nse-historical-data-free)
- **Format cutover:** The legacy bhavcopy runs through 5 July 2024 and UDiFF starts 8 July 2024, per NSE Circular No. 62424 dated 12 June 2024. NSE publishes no bhavcopy zip for weekend special sessions. The UDiFF cash file pattern is `BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip`. — [NikhilSuthar/indian-market-data data catalog (GitHub)](https://github.com/NikhilSuthar/indian-market-data/blob/main/docs/data-catalog.md); [Hikmah Technologies bhavcopy guide](https://hikmahtechnologies.com/blog/nse-bhavcopy-python/)
- **Delivery data:** `sec_bhavdata_full_DDMMYYYY.csv` (on nsearchives, under products/content) adds DELIV_QTY and DELIV_PER to the day's prices and volume. It has no ISIN column, so ISINs have to be joined from the UDiFF file (2024 onward) or the legacy file (before that). — [Hikmah Technologies](https://hikmahtechnologies.com/blog/nse-bhavcopy-python/); [VolumeLens bhavcopy guide](https://volumelens.com/learn/nse-bhavcopy-download-guide/)
- **Conflicting reports on archive availability:** A GitHub PR from about October 2026 says the legacy `sec_bhavdata_full` archive returns HTTP 403, and its fix switches to the UDiFF archive. Another source cites a `sec_bhavdata_full` archive covering 2022-01-03 to 2026-09-18. Unresolved, so test the URLs yourself. — [nse-oi-tracker PR #24 (GitHub)](https://github.com/VIGNESH6579/nse-oi-tracker/pull/24); [NikhilSuthar data catalog](https://github.com/NikhilSuthar/indian-market-data/blob/main/docs/data-catalog.md)
- **Index data:** niftyindices.com has free index history, including total-return indices and P/E ratios, but no intraday data. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- **Insider trading (PIT) disclosures:** NSE has a dedicated page for Reg 7(2) disclosures (read with Reg 6(2)) under the PIT Regulations 2015, with a date-range selector, plus a separate PIT annual page. — [NSE corporate filings – insider trading](https://nseindia.com/companies-listing/corporate-filings-insider-trading); [NSE PIT annual](https://nseindia.com/companies-listing/corporate-filings-pit-annual)
- **XBRL:** NSE runs an XBRL compliance filing system with downloadable files for categories including Reg 31 shareholding patterns and Reg 7(2) insider trading, plus a separate Annual Reports XBRL section. BSE has an XBRL filings page that lists "SAST Disclosures (Pdf)" among other categories. — [NSE XBRL information](https://www.nseindia.com/static/companies-listing/xbrl-information); [NSE annual reports XBRL](https://www.nseindia.com/companies-listing/corporate-filings-annual-reports-xbrl); [BSE XBRL filings](https://bseindia.com/corporates/xbrldetails.aspx)
- **BSE corporate announcements:** The unofficial `bse` package (BseIndiaApi, `pip install bse`; PyPI showed v3.3.4) wraps BSE announcements with pagination (increment page_no to get all announcements) and filters for date range, segment, category and subcategory. It also wraps corporate actions per scrip (`bse.corporateActions(scripCode)`). The docs say querying by scrip code is faster and uses less bandwidth. — [BseIndiaApi docs](https://bennythadikaran.github.io/BseIndiaApi/usage.html); [PyPI bse](https://pypi.org/project/bse/)
- **Bulk and block deals:** nsepython exposes "Getting Bulk Deals of NSE", "Getting Block Deals of NSE", "The Block Deals API" and "NSE Large Deal APIs". Its docs do not list insider trading or corporate actions functions. — [NSEPython documentation](https://unofficed.com/nse-python/documentation/)
- **Kaggle uploads:** Free, but provenance and gap handling are unknown, and updates depend on the uploader. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)

### Inferences
- For a days-to-weeks holding period, daily bhavcopies are enough. A clean pipeline would be: download legacy and UDiFF bhavcopies plus `sec_bhavdata_full`, join on symbol+series and ISIN, and store raw (unadjusted) prices. Corporate-action adjustment should be a separate, reproducible step.
- Insider (PIT 7(2)), SAST and bulk/block-deal data are the "smart money" disclosure feeds. They are all public exchange disclosures, so trading on them is clearly legal (see B1). The work is in collecting them reliably, not in any legal question.

### Gaps
- I could not confirm the exact first date of NSE bhavcopy, bulk/block-deal, PIT-disclosure or shareholding archives. "Well over a decade" is the best sourced statement.
- A search hit showed NSE shareholding downloads back to the quarter ending 31 Dec 2016, but that page (nseindia.com/static/investor-relations/shareholding) appears to be **NSE Ltd's own** shareholding, not listed companies', so I did not use it as evidence.
- One source title mentions "the close that changed in August 2026" in the bhavcopy ([bharathshiksha.com](https://bharathshiksha.com/articles/122-bhavcopy-every-field-explained.html)). I did not verify what changed, but a change in how the close is computed would matter for backtest consistency.
- I found no free official bulk API for BSE SAST, BSE bulk deals, or corporate-actions history. Only per-page or per-scrip queries were confirmed.

---

## A2. NSE/BSE blocking of automated requests, terms of use, and status of open-source libraries (2025–2026)

### Takeaway
NSE sits behind Akamai Bot Manager and blocks requests by **TLS fingerprint** and, per many reports, by **cloud/datacenter IP**. GitHub Actions runners (Azure, US/EU) commonly get 403s. NSE's Terms of Use explicitly prohibit "systematic or automated data collection", including scraping. Library status as of late 2026: **nsepython** was patched in October 2026 (v2.98, moved to curl_cffi); **jugaad-data** is maintained (last push March 2026); **nsepy** is dead (last release March 2020); **BseIndiaApi (`bse`)** is active.

### Cited Findings
- **Fingerprint blocking:** In an October 2026 update, the nsepython docs say NSE "tightened its Akamai Bot Manager protection" and `nsefetch()` began returning 403/404 challenge pages. The docs attribute this to a TLS/JA3 fingerprint check, not to IP blocking. The fix (v2.98) moves HTTP transport to `curl_cffi`, which impersonates Chrome's TLS. An older section of the same docs says the local edition does not work on cloud or web servers, that the server edition may need Indian servers, and that some countries are blocked completely. — [NSEPython documentation](https://unofficed.com/nse-python/documentation/)
- **Cloud IP blocks:** One project reports that NSE's quote-equity API behind `nsepython.nse_eq` returned 403 "Access Denied" from GitHub Actions runners. Another notes that GitHub Actions runs in Azure data centres (typically US/EU) and that NSE may return 401/403 to those IPs, and suggests running locally and committing the CSV. — [teljothomas/premarket-alert (GitHub)](https://github.com/teljothomas/premarket-alert); [parfactmatch-cloud/nse-institutional-flow (GitHub)](https://github.com/parfactmatch-cloud/nse-institutional-flow)
- **Historical cloud blocks:** Older reports describe NSE blocking cloud-provider IP ranges, including PythonAnywhere and Google Cloud. — [PythonAnywhere forum](https://www.pythonanywhere.com/forums/topic/14781/)
- **Workarounds seen in the wild:** One project queries Yahoo first for NSE symbols and keeps NSE as a fallback. — [networth-tracker PR #7](https://github.com/nishmethuku/networth-tracker/pull/7). Updating the browser User-Agent fixed a 403 for a NseIndiaApi user (anecdotal). — [NseIndiaApi issue #36](https://github.com/BennyThadikaran/NseIndiaApi/issues/36)
- **Rate limits:** No official numeric limit was found. NSEDownload warns of access issues from "requests per second exceeding the permissible threshold". — [NSEDownload (GitHub)](https://WWW.GITHUB.COM/NSEDownload/NSEDownload). INDfolio says NSE blocks clients that "hammer it" and advises downloading a few files at a time and caching everything. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- **NSE Terms of Use:** Users are barred from "systematic or automated data collection on or in relation to the Website or Mobile Application, including scraping, data mining, data extraction and data harvesting". The NSE Data & Analytics historical-data portal has a similar ban "without our express written consent". — [NSE Terms of Use](https://www.nseindia.com/nse-terms-of-use); [NSE historical-data portal ToU (PDF)](https://dotexdata.nseindia.com/TermsAndConditions/TermsofUse.pdf). Note: this wording comes from search-result snippets. I did not fetch the full pages.
- **jugaad-data:** The README says it "supports new NSE website". ecosyste.ms shows 36 open issues and a last push on 2026-03-13. Its `stock_df(symbol, from_date, to_date, series)` API is unchanged, and it caches responses to reduce the risk of being blocked. — [ecosyste.ms jugaad-data](https://awesome.ecosyste.ms/projects/github.com%2Fjugaad-py%2Fjugaad-data); [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- **nsepy:** Last released March 2020 and no longer maintained. INDfolio says to skip it. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- **yfinance (.NS suffix):** Unofficial. `auto_adjust=True` is the default, so prices won't match NSE's official close. Intraday limits are 1-minute data for 30 days, 2–90-minute data for 60 days and hourly data for 730 days. There are no futures or options. INDfolio considers it usable for daily data on liquid stocks. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)

### Inferences
- Archive files on `nsearchives.nseindia.com` (bhavcopy and similar) seem to get through more easily than the JSON APIs behind `www.nseindia.com/api/...`. Even so, collectors should run from an **Indian residential IP** (a home machine or Raspberry Pi) or an India-region VM, use browser-like TLS (curl_cffi), pace requests, and cache.
- Legal position: downloading published archive files at low volume for personal research is common practice, but it still falls under the ToU's broad "automated data collection" ban. The realistic consequences are IP blocking and breach of contract. I found no reports of NSE suing an individual. Where possible, prefer official channels (broker APIs, exchange archive files) over scraping the JSON APIs.

### Gaps
- I did not check whether NSE's robots.txt currently disallows archive paths. The nsepython docs say robots.txt "blocks webservers", but this is unverified.
- I did not research BSE's terms of use on scraping specifically, or BSE rate-limit behaviour.
- I did not research Indian criminal or civil exposure for scraping in breach of ToU (for example, IT Act 2000 s.43 "unauthorised access/downloading"). No cases against individual data collectors were found.
- I did not check the current status of `nsetools` or `openchart`.

---

## A3. Free broker APIs for Indian retail algo trading and market data (Zerodha, Upstox, Dhan, Fyers, Angel One, ICICI Breeze, Kotak Neo)

### Takeaway
As of late 2026, order-placement APIs are free at most brokers, but **free historical data is uneven**. Zerodha's free Personal plan has **no** market or historical data (the Connect plan is ₹500/month). Dhan's data API costs ₹499/month. **Angel One SmartAPI, Upstox, Fyers Standard and ICICI Breeze** are the strongest free-data options. Sources report Upstox daily candles back to 2000, Angel One intraday from 2016, and ICICI Breeze second-level data. Broker data is generally **unadjusted** and covers **live symbols only**, which creates survivorship bias. I found almost no confirmation of true sandbox or paper-trading environments.

### Cited Findings
- **Zerodha Kite Connect:**
  - The **Personal plan is free**. It covers orders, GTT, alerts, margins and portfolio, with "No historical or real-time data included."
  - The **Connect plan is ₹500/month per app** and adds WebSocket streaming and historical candles.
  - A new "Developer Credits" scheme, "effective from November 2026", gives Connect users with ≥₹500 brokerage in a calendar month 500 credits (₹500) toward the next renewal. The support page shows no last-updated date. — [Zerodha support: charges for Kite APIs](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/what-are-the-charges-for-kite-apis)
  - Conflict: a search-engine summary of the same page described the credits as effective "October 2026" with a ₹2,000 brokerage threshold. The fetched page says November 2026 and ₹500. I report the fetched version.
  - Earlier history: in 2025 Zerodha bundled historical data into the base Connect subscription, dropping the separate fee (forum reports date this to Feb 2025), and launched the free Personal API (24 Apr 2025 update). 2025 coverage put Connect at ₹2,000/month. I did not verify when it fell to ₹500. — [Kite forum](https://kite.trade/forum/discussion/14806/historical-data-is-now-free-with-base-kite-connect-subscription); [Zerodha Z-Connect update 24 Apr 2025](https://zerodha.com/z-connect/updates/free-personal-apis-from-kite-connect); [Marketcalls](https://www.marketcalls.in/fintech/zerodha-makes-trading-api-free-for-personal-use-bundles-historical-data-with-connect-api.html)
  - Kite gives only day candles for expired futures and nothing for expired options. The access token expires daily. — [Kite forum](https://kite.trade/forum/discussion/14806/historical-data-is-now-free-with-base-kite-connect-subscription); [CernoQuant, 25 Sep 2026](https://cernoquant.com/blog/broker-api-charges-comparison)
- **Angel One SmartAPI:**
  - Free API and market data, but a flat ₹20 per executed order plus taxes. — [CernoQuant](https://cernoquant.com/blog/broker-api-charges-comparison)
  - Intraday history from 2016 per its FAQ, at most 30 days of 1-minute candles per request, and 80 requests/minute. The FAQ says data "is not adjusted for any corporate actions". — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
  - One ranking claims a sandbox (unverified). — [AlphaStation](https://alphastation.in/best-algo-trading-api-india)
  - From 1 April 2026, API orders are accepted only from the registered primary static IP. Read-only calls are unaffected. — [CernoQuant](https://cernoquant.com/blog/broker-api-charges-comparison)
- **Upstox:**
  - No subscription. Sources describe the API as free but charging per order: about ₹10 per API order under an offer to 31 Dec 2026, though the figure has reportedly been revised. — [CernoQuant](https://cernoquant.com/blog/broker-api-charges-comparison); [AlphaStation](https://alphastation.in/best-algo-trading-api-india)
  - Minute candles from January 2022 and **daily candles from January 2000**. Expired derivatives need paid Upstox Plus. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
  - Conflicting claim: another source says Upstox's free 1-minute depth is 2 years (730 days). — [Vaaya](https://vaaya.ai/blog/nse-api)
- **Fyers:**
  - Free Standard plan; Prime is ₹499/month + GST. — [AlphaStation](https://alphastation.in/best-algo-trading-api-india)
  - Standard gives 1 year of intraday candles, 5 years of daily, 2 years of daily expired F&O, and 10 requests/day for expired intraday F&O. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- **Dhan (DhanHQ):**
  - Trading API is free. The Data API (live feeds and historical) is ₹499 + GST/month. Dhan uses a long-lived token, so there is no daily login. — [CernoQuant](https://cernoquant.com/blog/broker-api-charges-comparison)
  - The paid Data API includes up to 5 years of intraday history. — [AlphaStation](https://alphastation.in/best-algo-trading-api-india)
- **ICICI Breeze:**
  - ICICI says "There is no cost or fees which customer needs to pay to access Breeze API or the data". Normal brokerage applies. — [ICICI Breeze FAQ](https://icicidirect.com/faqs/f-and-o/breeze-api); [Breeze home](https://api.icicidirect.com/apiuser/home)
  - History depth conflicts: the product page says 3 years of second-level LTP data, while the official Python SDK page claims 10 years including 1-second OHLCV. — [Breeze Python SDK (GitHub)](https://github.com/Idirect-Tech/Breeze-Python-SDK)
- **Kotak Neo:**
  - API is free, with ₹0 brokerage on API trades under the "Trade Free" plan (reportedly since 1 Nov 2025). History is up to about 5 years, from 1 Jan 2021. These are secondary claims. — [Chittorgarh Kotak Neo API review](https://www.chittorgarh.com/broker/kotak-neo/api-for-algo-trading-review/12/); [OneTradeJournal](https://onetradejournal.com/trading-apis/historical-data-api-india)
- **QuantConnect India:**
  - LEAN integrates with Zerodha for live NSE/BSE equity trading, but **historical data for backtesting India Equity is not available** on QuantConnect, and **Zerodha has no paper trading on QuantConnect**. — [QuantConnect India Equity docs](https://www.quantconnect.com/docs/v2/drafts/india-equity.md); [QuantConnect Zerodha brokerage (LEAN CLI)](https://www.quantconnect.com/docs/v2/lean-cli/live-trading/brokerages/zerodha)
  - An India Equity Security Master is sourced from TrueData. — [QuantConnect Zerodha dataset](https://www.quantconnect.com/docs/v2/cloud-platform/datasets/zerodha)

### Inferences
- Cheapest viable stack: free exchange bhavcopies for EOD history; Upstox or Angel One for free daily and intraday candles; Zerodha Personal (free) or Kotak Neo (free) for order placement later. Broker data does not cover delisted names (A4), so it is not suitable as the backtest universe.
- Paper trading: no broker sandbox was confirmed, so plan to **self-build the paper-trading ledger**, simulating fills against next-day open/VWAP or the bhavcopy close.

### Gaps
- I found no official confirmation of sandbox or paper-trading environments at any broker, apart from one unverified claim for Angel One.
- I did not verify Groww's API (mentioned in a Vaaya comparison).
- Rate limits for most brokers are undocumented in what I retrieved. Only Angel One's 80 requests/minute was sourced.

---

## A4. Point-in-time and survivorship issues (delisted stocks, symbol changes, corporate-action adjustments)

### Takeaway
Broker instrument lists hold live symbols only, so a backtest built on them has survivorship bias. Daily bhavcopies include every stock that traded on each date, so the historical universe can be **rebuilt point-in-time** from them for free. Bhavcopy and broker prices are unadjusted, while yfinance adjusts by default. Mixing the two conventions creates fake gaps.

### Cited Findings
- Broker instrument files list only live symbols, so a backtest built from them drops companies that were removed and skews results. Each day's bhavcopy includes every stock that traded that day, so the universe can be rebuilt date by date. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- Bhavcopy and Angel One prices are unadjusted. A 1:1 bonus can halve a price overnight, which an unadjusted backtest reads as a crash. yfinance adjusts by default. Joining adjusted history from one source to raw recent data from another creates a fake gap at the seam, so use one convention throughout. — [INDfolio](https://indfolio.com/blog/nse-historical-data-free)
- Corporate actions per scrip are available from BSE through the unofficial `bse` package. — [PyPI bse 1.0.0](https://pypi.org/project/bse/1.0.0)

### Inferences
- Recommended approach: keep a raw bhavcopy store, build a corporate-actions table (splits, bonuses, rights, dividends) from exchange corporate-action pages or the BSE API, and compute back-adjustment factors yourself. Track symbol changes through ISIN, which is stable across symbol changes, instead of ticker. This is why the ISIN join in A1 matters.
- Delisted-stock price history can only be rebuilt from the bhavcopy archives. Coverage ends on the last trading day, and terminal values (for example, the buyback price in a delisting offer) need manual handling.

### Gaps
- I did not find or verify a free official NSE/BSE list of delisted companies, or a symbol-change history file. Such files are believed to exist on the NSE site but were not confirmed in this session.
- I found no free vendor offering survivorship-free, adjusted Indian EOD data.

---

## A5. Free compute/hosting for daily collectors (GitHub Actions, Oracle Always Free, Google Cloud) and whether exchange sites block them

### Takeaway
GitHub Actions cron is free but unreliable for NSE: runners are on Azure US/EU IPs that NSE often blocks, and schedules can be delayed or dropped. Scheduled workflows in public repos are auto-disabled after 60 days without repository activity. **Oracle's Always Free Arm allowance was reportedly halved in mid-2026**, to about 2 OCPU / 12 GB. The most robust free option is a home machine on an Indian residential IP. Separately, a **static IP is now required for API order placement** (B2), which affects where the live trading process can run.

### Cited Findings
- **GitHub Actions:** In a public repository, scheduled workflows are automatically disabled when no repository activity has occurred in 60 days. — [GitHub Docs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows). Scheduled runs may be delayed or, if load is sufficiently high, dropped. — [HackerNoon](https://hackernoon.com/your-github-actions-cron-job-can-disappear-without-failing)
- GitHub Actions runners are on Azure US/EU, and NSE returned 401/403 to them in several projects. — [parfactmatch-cloud/nse-institutional-flow](https://github.com/parfactmatch-cloud/nse-institutional-flow); [teljothomas/premarket-alert](https://github.com/teljothomas/premarket-alert)
- **Oracle Cloud Always Free:**
  - The allowance is disputed. Cached versions of Oracle's page show both "3,000 OCPU hours and 18,000 GB hours per month" (equivalent to 4 OCPU / 24 GB) and a newer "1 or 2 A1 instances, 2 OCPUs total". InfoQ reported a 15 June 2026 change that halved the allowance to about 2 OCPU / 12 GB, and community posts describe instances above 2 OCPU / 12 GB being disabled from 18 August 2026. — [Oracle Always Free resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm); [InfoQ, July 2026](https://infoq.com/news/2026/07/oracle-cloud-free-tier-limits/); [dev.to "The A1 halving"](https://dev.to/tinyvpslab/oracle-free-tier-limits-2026-the-a1-halving-15ki)
  - Idle reclaim: instances are deemed idle if 95th-percentile CPU is below 20% over 7 days. — [Oracle Always Free resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm)
- **Static IP for order placement:** From 1 April 2026 the static IP can come from an ISP, cloud or VPS provider. Zerodha cites a cost from around ₹1,500/year. One IP can be used across brokers but not shared with unrelated users at the same broker. Kite allows one primary and one secondary IP. — [Zerodha "In The Money", 31 Mar 2026](https://inthemoneybyzerodha.substack.com/p/sebi-algo-trading-changes-april-2026)

### Inferences
- Recommended architecture at ₹0: run collectors on a home PC or Raspberry Pi (Indian residential IP, which NSE is less likely to block). Optionally use GitHub Actions only for non-NSE sources (crypto exchange APIs, BSE, broker APIs), and keep a keepalive commit or monitoring to survive the 60-day disable.
- An Oracle Always Free VM in an Indian region (Mumbai or Hyderabad, if available on the tenancy) would provide a fixed public IP for the later live-trading phase. It must stay above the idle threshold, and whether NSE blocks Oracle IP ranges is unverified.
- During paper trading no orders are sent, so **no static IP is needed**. Angel One explicitly says read-only calls are unaffected.

### Gaps
- I did not verify Google Cloud's free tier in this session. My understanding, unverified, is that the e2-micro free VM is US-region only, which makes it likely to be blocked by NSE and not usable as an Indian static IP.
- I did not verify which Oracle regions accept new Always Free A1 capacity in India, or whether NSE blocks Oracle Cloud IP ranges.
- I did not research GitHub Actions free-minute limits for 2026 (public repos have historically been free).

---

## A6. Backtesting tools for Indian markets and realistic transaction costs and taxes (verified current rates)

### Takeaway
For EOD multi-week strategies, **vectorbt (open source)** is fast for research. **backtrader** is stable but largely unmaintained (community forks exist). **zipline-reloaded** works but needs custom data bundles. QuantConnect has no Indian backtest data. Delivery-trade costs as of late 2026 (Zerodha's schedule): STT 0.1% on **both** buy and sell, NSE transaction charge 0.00307%, stamp duty 0.015% on the buy side, SEBI fee ₹10/crore, 18% GST on (brokerage + transaction + SEBI charges), and DP charge ₹15.34 per scrip per sell day. **STCG on listed equity is 20% and LTCG 12.5% above ₹1.25 lakh**, unchanged by Budget 2026. Under the Income-tax Act, 2025 the STCG provision is reportedly s.196 (formerly s.111A).

### Cited Findings
- **Zerodha equity delivery charges:** brokerage ₹0; STT 0.1% on buy and sell; transaction charges NSE 0.00307% and BSE 0.00375%; GST 18% on (brokerage + SEBI + transaction charges); SEBI ₹10/crore; stamp duty 0.015% (₹1,500/crore) on the buy side; DP charge ₹15.34 per scrip sold, regardless of quantity (₹3.5 CDSL + ₹9.5 Zerodha + ₹2.34 GST). Intraday STT is 0.025% on the sell side only. — [Zerodha charges](https://zerodha.com/charges/)
- **Delivery STT is unchanged in 2026:** Budget 2026 raised derivatives STT only (futures 0.02%→0.05%, option sales 0.1%→0.15%, exercised options 0.125%→0.15%). Delivery equity stays at 0.1% per side. — [Bajaj Broking 2026 tax guide](https://www.bajajbroking.in/share-market-news/stt-ltcg-and-stcg-on-stocks-in-india-2026-tax-guide)
  - Conflict: one source says delivery STT is 0.15%. This appears to be an error. — [Patron Accounting](https://www.patronaccounting.com/blog/itr-capital-gains-notifications-2026-what-changed)
- **Capital gains rates:** STCG on STT-paid listed equity is 20% and LTCG 12.5% above ₹1.25 lakh, unchanged for tax year 2026-27. — [TaxGarden](https://taxgarden.in/blog/income-tax-on-sale-of-listed-shares-stcg-ltcg-india-ay-2026-27); [Bajaj Broking](https://www.bajajbroking.in/share-market-news/stt-ltcg-and-stcg-on-stocks-in-india-2026-tax-guide)
  - Under the Income-tax Act, 2025 (effective 1 April 2026) the s.111A rule reportedly sits in s.196. — [TaxClue s.111A](https://taxclue.in/section-111a); [Patron Accounting](https://www.patronaccounting.com/blog/itr-capital-gains-notifications-2026-what-changed)
- **Backtesting libraries:** Secondary 2026 blogs describe backtrader's original maintainer as less active ("not abandoned but it's not in active development"), with maintained community forks. zipline-reloaded is "the live fork" but needs data ingested into its bundle format. vectorbt is the speed leader (0.7 s vs 14.2 s for backtrader in one author's test) but has no live trading. — [dev.to (pickuma)](https://dev.to/pickuma/python-backtesting-frameworks-compared-backtrader-vectorbt-and-zipline-reloaded-41l8); [TradeSight blog](https://rmbell09-lang.github.io/tradesight/blog/backtrader-alternative-python-2026.html); [dev.to (TildAlice)](https://dev.to/tildalice/backtrader-vs-zipline-5-year-sp-500-speed-memory-test-24d)
- **QuantConnect:** no historical India Equity data for backtests. — [QuantConnect docs](https://www.quantconnect.com/docs/v2/drafts/india-equity.md)

### Inferences
- Worked round-trip cost estimate from Zerodha's schedule, excluding slippage. These are my arithmetic, not sourced figures.

  | Item | ₹1,00,000 position, buy then sell | ₹10,000 position |
  |---|---|---|
  | STT (0.1% × 2 sides) | ₹200 | ₹20 |
  | NSE transaction charge (2 sides) | ₹6.14 | ₹0.61 |
  | Stamp duty (buy side) | ₹15 | ₹1.50 |
  | SEBI fee | ₹0.20 | ₹0.02 |
  | GST | ₹1.14 | ₹0.11 |
  | DP charge | ₹15.34 | ₹15.34 |
  | **Total** | **≈ ₹238 (≈0.24%)** | **≈ ₹37.6 (≈0.38%)** |

  The flat DP charge dominates at small position sizes. Assume extra slippage of roughly 0.2–1% per side for small and micro caps. This is an assumption, not sourced.
- For weekly rebalancing, the 0.2% STT round trip alone costs about 10% per year of turnover drag if the whole book turns over weekly. Strategies need real edge or lower turnover.
- STCG at 20% applies to holdings of 12 months or less. Losses can offset gains under capital-gains rules, unlike crypto.

### Gaps
- I did not verify whether frequent delivery trading by an individual could be treated as **business income** instead of capital gains under the Income-tax Act, 2025, or whether the earlier CBDT guidance on that choice continues.
- I found no sourced data on realistic slippage or impact costs for Indian small and micro caps. NSE publishes impact-cost data for index constituents, but I did not retrieve it.
- I did not verify whether vectorbt PRO's licensing changed, or the 2026 status of the vectorbt open-source repo.

---

## B1. SEBI PIT Regulations 2015: UPSI, "generally available information", and legality of trading on public alternative data

### Takeaway
UPSI is information about a company or its securities that is **not generally available** and is likely to materially affect price. "Generally available information" (Reg 2(1)(e)) is information "accessible to the public on a non-discriminatory basis". SAT's FCRPL ruling (published Feb 2024) held that GAI is **not limited to stock-exchange dissemination**: specific media reports suffice, and paid access does not make information "discriminatory". Trading on genuinely public alternative data (flight tracking, permits, court cause lists, filings) is therefore consistent with the regulations as interpreted. The legal risk comes from *how* data is obtained (from insiders or connected persons, through leaks, or by bypassing access controls), not from its being alternative. I found **no SEBI guidance or case on alternative data specifically**.

### Cited Findings
- **Reg 2(1)(e):** GAI is "information that is accessible to the public on a non-discriminatory basis". Selective sharing with analysts before exchange filing is not GAI. — [The Legal Bridge PIT notes](https://thelegalbridge.in/notes/pit-definitions-upsi-insider-connected-person/)
- **Reg 2(1)(g):** an "insider" is any person who is "(i) a connected person; or (ii) in possession of or having access to unpublished price sensitive information". Outsiders who receive UPSI are insiders under the second limb. — [The Legal Bridge](https://thelegalbridge.in/notes/pit-definitions-upsi-insider-connected-person/)
- **Reg 2(1)(n):** UPSI is "any information, relating to a company or its securities, directly or indirectly, that is not generally available which upon becoming generally available, is likely to materially affect the price". It is followed by an illustrative list (results, dividends, capital structure, M&A, KMP changes and so on). — [The Legal Bridge](https://thelegalbridge.in/notes/pit-definitions-upsi-insider-connected-person/)
- **UPSI list expanded 2025:** The amendment notified 11 March 2025 took effect 9 or 10 June 2025 (sources differ on the day). It adds many events, such as rating changes, fund-raising proposals, restructuring and litigation, as illustrative UPSI. — [Chambers](https://chambers.com/articles/amendments-to-the-sebi-prohibition-of-insider-trading-regulations-2015-widening-the-scope-of-un); [Vinod Kothari, Mar 2025](https://vinodkothari.com/2025/03/sebi-elongates-unpublished-price-sensitive-information-list/)
- **FCRPL v. SEBI (SAT, Appeal No. 81 of 2021; blog dated 7 Feb 2024):**
  - SAT set aside a WTM order that had treated GAI as only exchange-disseminated information. It held that fairly specific news coverage of the HomeTown/FabFurnish restructuring made the information generally available.
  - The blog notes that the 2015 Regulations do not define "non-discriminatory access", and that access on payment does not make information discriminatory, because anyone willing to pay can get it.
  - Whether information is GAI is a mixed question of law and fact, decided case by case. The ruling relied on *63 Moons* (2018: a single specific Economic Times article sufficed) and *Bharti Airtel* (2020). — [Cyril Amarchand Mangaldas Dispute Resolution blog](https://disputeresolution.cyrilamarchandblogs.com/2024/02/sats-verdict-in-fcrpl-others-v-sebi-setting-the-dust-on-interpretation-of-generally-available-information-in-insider-trading-cases/); [Lexology](https://www.lexology.com/library/detail.aspx?g=f9cc9326-ac9d-4c3c-af0a-abe2d8a3055a)
- **Shruti Vora v. SEBI (SAT):** UPSI does not cover GAI, and UPSI applies where the recipient is aware the information is unpublished and price-sensitive, which SEBI must show on a preponderance of probability. — [FinSecLaw](https://www.finseclaw.com/article/sat-order-matter-shruti-vora-v-sebi)
- A December 2025 SEBI order in an Adani Green matter reportedly treated information as GAI because detailed media reports of the acquisition had been published. This is secondary and unverified. — [search summary citing Lexology / FinSecLaw coverage; primary not retrieved]

### Inferences
- **Safe:** systematic trading on exchange disclosures (PIT 7(2) insider trades, SAST, bulk/block deals, shareholding changes), public registries, court cause lists, government permit portals, ADS-B/flight-tracking feeds, satellite or web data anyone can access (paid or free). All of these are "accessible to the public on a non-discriminatory basis".
- **Risky:** data sourced from company employees, vendors or auditors (connected persons); leaked documents; data obtained by circumventing logins or paywalls without authorisation. Also risky: information that is technically public but is in substance a company's *own* undisclosed price-sensitive event and reached you through a non-public channel. Possession of UPSI makes you an "insider" under Reg 2(1)(g)(ii) even if you are not connected to the company.
- Keep an audit trail (source URL, timestamp of public availability) for every alternative-data signal. It is cheap protection if questioned.

### Gaps
- I found **no SEBI circular, FAQ, informal guidance or enforcement action** addressing alternative data (satellite, flight tracking, web-scraped data) as GAI or UPSI.
- I did not retrieve the primary SAT orders. FCRPL and Shruti Vora are cited through law-firm and legal blogs.
- I did not verify the Adani Green December 2025 order.

---

## B2. SEBI's retail algorithmic trading framework (circular 4 Feb 2025) – dates, thresholds, static IP, algo IDs, white/black box, self-developed algos

### Takeaway
The framework (SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013) was postponed from 1 Aug 2025, then 1 Oct 2025, and **became applicable on 1 April 2026**. For a self-coded personal algo below **10 orders/second** there is **no strategy registration**, but you need:
- a **whitelisted static IP** for API orders;
- 2FA/OAuth API access;
- exchange algo tagging, which the broker handles.

A **20 Nov 2026 NSE circular** limits static-IP API access for retail clients to self-declared "tech-savvy retail investors". They must sign an undertaking accepting responsibility for losses from their algo logic and **waiving the exchange grievance mechanism** for such losses. Manual orders through the app are not affected.

### Cited Findings
- **Circular basics:** circular no. SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013, dated 4 Feb 2025; originally effective 1 Aug 2025, with exchange implementation standards due by 1 Apr 2025. — [SEBI circular page](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html); [TaxGuru circular text](https://taxguru.in/sebi/sebi-circular-safer-participation-retail-investors-algorithmic-trading.html)
- **Extensions:** to 1 Oct 2025 (circular of 29 Jul 2025), then to **1 April 2026** (SEBI circular of 30 Sep 2025). — [SEBI 30 Sep 2025 extension circular](https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html); [Zerodha In The Money, 31 Mar 2026](https://inthemoneybyzerodha.substack.com/p/sebi-algo-trading-changes-april-2026)
- **Circular provisions:**
  - All algo orders must carry "a unique identifier provided by Stock Exchange".
  - Brokers may not "permit open APIs". Access is only through a "unique vendor client specific API key and static IP whitelisted by the broker", with two-factor authentication and OAuth.
  - **Self-developed algos by tech-savvy retail investors must be registered with the exchange through the broker only if they exceed the order-per-second threshold.** Such algos may be used by the investor's "family", defined as "self, spouse, dependent children and dependent parents", but not by other investors.
  - **White box** algos are those "where logic is disclosed and replicable". **Black box** algo providers must register as Research Analysts and keep a research report per algo.
  - The threshold itself was left to the exchanges' Brokers' Industry Standards Forum. — [TaxGuru circular text](https://taxguru.in/sebi/sebi-circular-safer-participation-retail-investors-algorithmic-trading.html)
- **Threshold = 10 orders/second:**
  - Below 10 OPS: no strategy-specific approval, but baseline rules (static IP, market protection) apply.
  - Above 10 OPS: registration through broker and exchange, plus an audit and a cost. — [Zerodha In The Money](https://inthemoneybyzerodha.substack.com/p/sebi-algo-trading-changes-april-2026)
  - Some secondary sources say the threshold is measured per exchange per client, others per exchange per segment. — [FlyTradr](https://www.flytradr.com/blog/sebi-algo-trading-rules-retail-traders-india-2026); [TradeVectors](https://tradevectors.com/blog/sebi-retail-algo-trading-rules/)
- **Static IP details:**
  - Mandatory for all API users regardless of order rate.
  - Can come from an ISP, cloud or VPS provider (about ₹1,500/year cited).
  - One IP can be used across multiple brokers, but not shared across unrelated users within one broker.
  - Kite allows a primary and a secondary IP. Family members may share an IP through one developer account.
  - Use market protection (not zero) on market orders.
  - Manual trades through Kite web or mobile are not affected. — [Zerodha In The Money](https://inthemoneybyzerodha.substack.com/p/sebi-algo-trading-changes-april-2026)
- **NSE implementation standards (circular NSE/INVG/67858, 5 May 2025):** require a client static IP linked to the broker. Secondary sources say NSE's rules state "Algo orders with order type as Market Order are not permitted" in the cash segment. I did not verify this against the PDF, and it sits uneasily with Zerodha's "market protection on market orders" guidance. — [Business Standard, May 2025](https://www.business-standard.com/markets/news/nse-issues-algo-trading-compliance-standards-retail-safety-125050501327_1.html); [Zerodha overview of NSE circular](https://zerodha.com/z-connect/general/a-comprehensive-overview-of-nses-circular-on-the-new-retail-algo-trading-framework)
- **20 Nov 2026 NSE circular (effective immediately):**
  - Brokers and empanelled algo providers must not give static-IP access to retail clients who are not "tech-savvy retail investors".
  - Qualifying individuals who write their own algos must sign an undertaking accepting responsibility for losses caused by their algo logic and giving up the exchange investor-grievance mechanism for such losses.
  - Third-party strategies must come from an empanelled provider, be hosted on the broker's servers, and originate from the broker's infrastructure.
  - Broker penalty: ₹5,000 per client, capped at ₹1 lakh for a first violation, with escalation after that.
  - Source article dated 23 Nov 2026 (updated 25 Nov 2026); it gives no circular number. — [Angel One news](https://www.angelone.in/news/market-updates/nse-limits-static-ip-access-in-retail-algo-trading-sets-penalties-for-brokers); [TeamLease RegTech](https://teamleaseregtech.com/updates/article/61507/nse-issued-a-circular-regarding-compliance-with-the-guidelines-on-safe)
- **Angel One read-only exemption:** read-only API calls (for example, the trade book) are not subject to the static-IP rule. — [CernoQuant](https://cernoquant.com/blog/broker-api-charges-comparison)

### Inferences
- For this project (EOD signals, holds of days to weeks, a handful of orders per day), the 10-OPS registration threshold will never be hit. The obligations are: get a static IP, register it with the broker, sign the tech-savvy undertaking, use API keys with 2FA/OAuth, and use limit orders (or market orders with non-zero protection).
- **Simplest compliant path for small real money:** generate signals automatically, then place orders **manually** in the broker app, or set GTT orders by hand. Manual orders are outside the algo framework, so no static IP or undertaking is needed. Move to API execution only once it is worth the static-IP setup.
- The family-use carve-out means the same self-built algo can legally run for a spouse or dependent family, but not for friends or for paying users. Offering it to others would require empanelment, and for black box, Research Analyst registration.
- The SEBI framework covers securities trading through SEBI-registered brokers. **It does not apply to crypto** (see B4).

### Gaps
- I could not retrieve the NSE retail-algo FAQ PDF (3 Nov 2025) or the 20 Nov 2026 circular PDF (fetch timed out or no circular number was found). How OPS is computed (per client per exchange, or per segment) and the cash-segment market-order ban are unverified against primary text.
- I found no SEBI or exchange guidance on whether a home broadband "static IP" add-on from an Indian ISP is acceptable. Zerodha says ISP IPs are acceptable.
- BSE's parallel implementation circulars were not checked.

---

## B3. Exchange data licensing: storing and redistributing NSE data; personal use; real-time data

### Takeaway
NSE's website ToU ban automated collection. NSE's data policies (Data Sharing & Usage Policy, Non-Display Policy) require a paid licence and agreement for redistribution, display, non-display (algorithmic) use of real-time feeds, and index creation. I found **no explicit personal-use carve-out**. Storing EOD data privately for your own research is low-risk in practice. **Redistributing it (publishing datasets, a public dashboard, selling signals that include raw exchange data) is clearly licensable.**

### Cited Findings
- NSE website ToU prohibit "systematic or automated data collection … including scraping, data mining, data extraction and data harvesting". — [NSE Terms of Use](https://www.nseindia.com/nse-terms-of-use) (via search snippet)
- Under the Non-Display Policy, subscribers must pay fees and hold an agreement for display or redistribution of market data. Index creation needs a separate agreement and fees. An exchange circular states that exchange-supplied data is for internal use only and not for redistribution. — [NSE Non-Display Policy (PDF)](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Non_Display_Policy.pdf); [NSE Data Sharing & Usage Policy (PDF)](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/NSE_Data_Sharing%26Usage_Policy.pdf); [NSE data policy page](https://www.nseindia.com/market-data/nse-data-policy)
- niftyindices.com has its own Terms of Use. — [NIFTY Indices ToU](https://niftyindices.com/terms-of-use)

### Inferences
- Real-time data for a retail algo should come through a broker API (the broker holds the exchange licence and passes it on to its client), not from scraping NSE's live quote pages.
- If the user ever publishes research or a dashboard, publish derived signals or statistics, not raw exchange price files, and check the NSE Data licence terms first.

### Gaps
- I did not read the full text of NSE's data policies. The statements above come from search snippets, and I found no clause that explicitly addresses an individual storing EOD data for personal, non-commercial use.
- I did not research BSE data licensing terms.

---

## B4. Crypto in India: tax, TDS, FIU-IND registration, legality of foreign exchanges, algo trading via exchange APIs

### Takeaway
Crypto (VDA) gains are taxed at a **flat 30% (plus surcharge/cess), with no deduction except cost of acquisition, no set-off of losses against anything, and no carry-forward**. A **1% TDS** applies on transfers. This regime carries over into the Income-tax Act, 2025. Every exchange serving Indian users, offshore or domestic, must register with **FIU-IND** under PMLA. Non-compliant offshore exchanges have been fined and URL-blocked (Binance fined and then registered in 2024; Bybit fined ₹9.27 crore and blocked; OKX exited in 2024; 25 exchanges targeted in Oct 2025). Holding crypto on foreign exchanges or in self-custody must be disclosed as foreign assets (Schedule FA). As of December 2026 a Parliamentary panel has asked for a review of the 30% / 1% regime, with **no change enacted**.

### Cited Findings
- **Official Income Tax Department note (6 Jan 2026):** "The income from the transfer of VDA shall be taxable at the rate of 30% without deduction of any expenditure (other than the cost of acquisition, if any) or allowance or set-off of any loss". VDA losses cannot be carried forward. — [Income Tax Dept: Taxation of VDA (PDF, 2026-01-06)](https://www.incometaxindia.gov.in/documents/20117/42998/Taxation-of-Virtual-Digital-Asset-VDA_2026-01-06_06-43-57_cfe04a_en.pdf/153706c8-7b5c-77d4-fc56-624c50ece1b0)
- **Section numbering under the Income-tax Act, 2025:** sources differ. VDA taxation is cited as s.194 (Table S.No.4) by some and s.67A by another (unconfirmed). TDS on VDA transfers is cited as s.393 (successor to s.194S). — [TaxGuru on VDA under ITA 2025](https://taxguru.in/income-tax/vda-tax-income-tax-act-2025-cross-border-gaps-carf.html); [IH Khan blog](https://www.ihkhan.in/blog/using-binance-bybit-from-india-fiu-ind-tds-reporting.html)
- **TDS thresholds:** secondary sources give ₹50,000/year for specified persons and ₹10,000 for others, but they conflict. — [Complead](https://complead.ai/blog/cryptocurrency-regulations-in-india); [APAC Money](https://apacmoney.com/post/india-crypto-tax-regulation)
- **Offshore exchanges:** a registered offshore exchange deducts 1% TDS for Indian users. If an Indian resident trades on a foreign exchange that does not deduct TDS, the resident still owes the 30% tax on worldwide income. Crypto held on foreign exchanges or in self-custody is a foreign asset to disclose in Schedule FA. — [IH Khan blog](https://www.ihkhan.in/blog/using-binance-bybit-from-india-fiu-ind-tds-reporting.html); [TaxGuru](https://taxguru.in/income-tax/vda-tax-income-tax-act-2025-cross-border-gaps-carf.html)
- **LRS/FEMA:** buying crypto abroad with remitted funds counts toward the LRS limit of USD 250k/year, and "presently, cryptocurrency or VDA is not specifically envisaged under FEMA". — [Mondaq: VDAs and overseas investment routes](https://webiis08.mondaq.com/india/fin-tech/1708916/virtual-digital-assets-vdas-in-india-and-overseas-investment-routes)
- **CARF:** the Income Tax Department has published a guidance note on crypto-asset reporting obligations, signalling cross-border reporting of exchange accounts. — [Income Tax Dept CARF guidance (PDF)](https://www.incometaxindia.gov.in/documents/d/guest/e-book-guidance-note-crypto-asset-reporting-obligations-pdf)
- **Enforcement:**
  - FIU-IND fined Binance about ₹18.82 crore (USD 2.25M) under PMLA in June 2024, after Binance had registered. — [Business Today, 20 Jun 2024](https://www.businesstoday.in/amp/technology/news/story/225-million-fine-imposed-on-crypto-exchange-binance-by-fiu-india-for-violation-of-laws-434002-2024-06-20); [Decrypt](https://decrypt.co/244850/binance-registers-with-indias-fiu-after-paying-2-25-million-fine)
  - OKX stopped serving India, with withdrawals due by 30 Apr 2024. — [Cointelegraph](https://cointelegraph.com/news/okx-terminates-services-india-tells-users-withdraw-funds)
  - Bybit restricted India services from 12 Jan (2025) while seeking registration, and was fined about ₹9.27 crore. FIU-IND said Bybit's continued non-compliance led it to block Bybit's websites. — [The Block](https://www.theblock.co/amp/post/334021/bybit-india-restrictions); [Inc42](https://inc42.com/?p=498220)
  - In October 2025 India cracked down on 25 exchanges, including BingX, LBank and CoinW, for compliance failures. — [TechCrunch, 2 Oct 2025](https://techcrunch.com/2025/10/02/india-cracks-down-on-25-crypto-exchanges-including-bingx-lbank-coinw-over-compliance-failures/)
- **December 2026 news:** the Parliamentary Standing Committee on Finance asked for a time-bound review of the 30% tax and 1% TDS. The Finance Ministry reportedly argued that cutting TDS to 0.01% could ease liquidity and curb offshore migration. The same report says Kraken was fined ₹8.65 crore for AML violations. Secondary source; no law change found. — [CoinReporter, Dec 2026](https://www.coinreporter.io/2026/12/india-parliamentary-panel-review-30-percent-crypto-tax-1-percent-tds/)
- The FIU-IND registered count is reported variously as 49 or 54–55 (2026). Secondary and conflicting. — [Complead](https://complead.ai/blog/cryptocurrency-regulations-in-india)
- **Algo trading via Indian exchange APIs:** CoinDCX publishes a trading API and a guide to integrating your own trading algorithm. Its API covers futures as of Oct 2026. — [CoinDCX API](https://coindcx.com/api); [CoinDCX algo guide](https://coindcx.com/blog/crypto-bot-trading/how-to-do-algo-trading-coindcx/)
- Delta Exchange India runs a separate India deployment (`api.india.delta.exchange`, with separate keys) and is supported by CCXT. — [CCXT docs](https://docs.ccxt.com/docs/comparisons/ccxt-vs-delta-api)
- CoinDCX is described as FIU-registered with TDS deducted automatically (third-party claim). — [Koinly](https://koinly.io/blog/best-crypto-exchange-india/)

### Inferences
- Taxes dominate a crypto strategy's design. With no loss set-off, a strategy whose gross wins and losses net to zero still pays 30% on the gross winners. Each sale also locks up 1% as TDS until the tax return is filed. High-turnover crypto strategies are therefore structurally disadvantaged. Weekly-or-slower turnover, and evaluating backtests **after tax at trade level** (taxing each winning trade at 30% and giving losses no credit), are essential.
- **Free public crypto market data** (exchange REST/WebSocket APIs, through CCXT) has none of the NSE access or licensing problems. It is the easier half of the data pipeline.
- Using an FIU-registered exchange (Indian, or an offshore one that has registered) keeps TDS and reporting clean. Using unregistered offshore exchanges is not explicitly illegal for the *user* in what I found, but those sites can be URL-blocked, and the user must self-report and pay tax and disclose foreign assets.
- No SEBI algo-trading rules apply to crypto. Exchange API terms and PMLA/KYC apply instead.

### Gaps
- I could not confirm the authoritative section numbers for VDA tax and TDS under the Income-tax Act, 2025 (s.194 vs s.67A; s.393).
- I did not verify the TDS thresholds against the primary text.
- I did not verify the current FIU-IND registration status of Delta Exchange India, or WazirX's status after its 2024 hack.
- I found no primary source on whether an Indian resident individual breaches FEMA by trading on an unregistered offshore exchange. Mondaq says crypto is "not specifically envisaged under FEMA".

---

## B5. Privacy: DPDP Act 2023 relevance when tracking individuals (e.g., promoters' private jets) versus companies

### Takeaway
The DPDP Act 2023 is now operational. The DPDP Rules were notified on 13/14 November 2025, with phased compliance over 18 months, so full obligations arrive around May 2027. **Section 3(c)(ii) excludes personal data made publicly available by the data principal or by someone legally obliged to publish it.** That likely covers many public sources: statutory filings, PIT disclosures naming promoters, court lists. Data about **companies** is not personal data. Tracking **individuals**, for example linking ADS-B flight data to a named promoter, is personal-data processing. Whether aggregating public data keeps it inside the 3(c)(ii) exclusion is **legally unsettled**.

### Cited Findings
- Section 3(c)(ii): the Act does not apply to "personal data made or caused to be made publicly available by the Data Principal to whom it relates, or by another person who is under a legal obligation to make it publicly available". The Act does not say whether aggregation, enrichment, profiling or inference removes the exclusion. — [India Briefing](https://www.india-briefing.com/news/india-dpdp-act-publicly-available-personal-data-46899.html/)
- The DPDP Rules 2025 were notified in November 2025: the gazette is dated 13 Nov and PIB publicised them on 14 Nov. They set an 18-month phased compliance period. Consent-manager provisions (Rule 4) take effect 14 Nov 2026, and other provisions follow by about May 2027. — [PIB backgrounder](https://pib.gov.in/PressReleasePage.aspx?PRID=2190655); [Delhi IT Dept annexure](https://it.delhi.gov.in/sites/default/files/IT/generic_multiple_files/annexure-i.pdf); [Chambers](https://chambers.com/articles/s-r-data-india-s-digital-personal-data-protection-regime-takes-effect); [Khaitan & Co ERGO, 15 Nov 2025](https://www.khaitanco.com/sites/default/files/2025-11/ERGO%20-%20Digital%20Personal%20%20Data%20Protection%20Rules%20-%2015%20November%202025.pdf)

### Inferences
- **Low risk:** company-level signals (corporate filings, factory permits in a company's name, company-owned aircraft registrations, court cases naming companies, shipping data).
- **Higher risk:** building profiles of named individuals' movements (promoters' private jets, residences), especially if stored long-term or shared. Even if 3(c)(ii) or a personal-purpose exemption applies, this is reputationally sensitive and could raise privacy and harassment issues beyond DPDP.
- Practical design: key the signals to companies and aircraft tail numbers registered to companies, not to people. Keep raw individual-level data minimal and private, and do not publish it.
- DPDP s.3(c)(i) is believed to exclude processing by an individual for "personal or domestic purpose". **I did not verify this in this session.** If it is correct, a purely private trading-research system may fall outside the Act, though that is untested for investment use.

### Gaps
- I found no Indian guidance or case on flight-tracking or ADS-B data as personal data, or on profiling promoters from public data for trading.
- I did not verify the text or interpretation of DPDP s.3(c)(i) (the personal/domestic purpose exclusion) for a personal investment system.
- I did not cover other potentially relevant laws (IT Act 2000 s.43/66 on unauthorised access; the right to privacy under *Puttaswamy*).
