# "Jet-tracking-like" physical and administrative data trails in India (as leading signals for Indian equities)

Research date: 2026-12-24. Scope: India-focused physical/administrative data trails that may reveal corporate events days–months before announcement. End use: private quant algorithm for Indian equities. Constraint honoured: nothing below recommends bypassing logins/CAPTCHAs; trails that are CAPTCHA-gated are flagged as such.

Legend: **[UNVERIFIED]** = from a single secondary/vendor/search-snippet source or not opened directly; **[NOT OPENED]** = article title/URL seen but body not read.

---

## Q0. Baseline: what did the 2018 Oxford/armasuisse corporate-jet study and the Quandl/Bloomberg jet datasets actually show?

### Takeaway
The Strohmeier et al. (IEEE EuroS&P 2018) paper is a small-sample proof of concept: 88 jets of 36 US/EU-listed corporations, 7 M&A cases, all 7 targets visited by the buyer's jet in the year before announcement, last visit on average 61 days before, vs a control group of 31 firms. Commercial products (Quandl CAI, 2018; JetTrack via Bloomberg Enterprise) productised this for US issuers. The famous "win" (Occidental–Berkshire, April 2019) gave ~2 days' lead, and the press itself called it a "rare victory."

### Cited Findings
**Oxford/armasuisse paper**
- Title/venue: "The Real First Class? Inferring Confidential Corporate Mergers and Government Relations from Air Traffic Communication," Martin Strohmeier, Matthew Smith, Vincent Lenders (armasuisse), Ivan Martinovic. Presented at IEEE European Symposium on Security & Privacy (EuroS&P), April 2018. — [Oxford ORA record](https://ora.ox.ac.uk/objects/uuid%3A3df6e2a7-f82a-4119-9326-6c658c559b8e); [Oxford CS abstract](https://www.cs.ox.ac.uk/publications/publication11526-abstract.html)
- Data: OpenSky Network crowdsourced ADS-B/Mode S data. The wider dataset covered over 200,000 aircraft across 18 months. Aircraft-owner metadata came from several public registries and spotter databases, e.g. a 747,126-aircraft online source, an October 2016 database of 147,084 rows, the FAA registry for US aircraft, and plane-spotter databases. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- Corporate sample: 88 corporate jets "clearly identifiable as registered to a major corporation listed on the major European or US stock market indexes," belonging to 36 companies. 75 were seen by OpenSky from 1 Jan 2016 to 30 Jun 2017, giving 12,008 flights with landings and a median of 91 completed flights per trackable corporate aircraft. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- M&A ground truth: acquisitions announced 1 Jul 2016–30 Jun 2017. They were restricted to **European targets**, because those HQs sit in OpenSky's dense low-altitude coverage core. That left 7 acquisitions by 5 buyers (3 EU buyers, 4 US). A "landing" was proxied by the last known position below 1,000 m within 100 km of the target HQ. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- Results (Table 6):
  - All 7 targets were visited by the buyer's aircraft in the year before announcement. The last visit was on average 61.43 days before; per-case values were 50, 25, 20, 8, 325, 1 and 1 days.
  - 5 of 7 buyers landed near the target HQ in the month before announcement, 2–12 times each. The average of 3 visits compares with 0.4 for a control group of 31 unrelated US/EU listed corporations with jets.
  - Over a 2-month window, 6 of 7 targets were visited, averaging 2 visits/month vs 0.33 for the control group.
  - The mean combined share-price change of the involved listed companies on announcement day was 7.9%. The two cases visited the day before announcement had moves of 20.29% and 23.18%.
  - The authors acknowledge "false positives are always possible" and do not establish causation. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- Government side: 542 verified aircraft of 113 governments; 19,303 flights with identifiable landings (2016–H1 2017); more than 700 sensors. Spatio-temporal clustering was calibrated on EU summits, using a range of about 1 degree (~111 km) and clusterSize 5. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- Mitigation analysis (samples of 500 aircraft per group):
  - 56.0% of tracked business aircraft were filtered (block-listed) on popular commercial flight trackers.
  - Over 68% of business jets used "obvious obfuscation tactics" in public registers (shell LLCs, offshore registration).
  - ADS-B Exchange runs without block lists.
  - Authors' ethical stance: "business aircraft... have not only a requirement for but also a right to privacy."
  - Authors note that paying airport employees for in-person observation of executives' movements may be illegal. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)

**Quandl Corporate Aviation Intelligence (CAI)**
- Launched 26 Apr 2018. It covers more than 26,000 private aircraft and was pitched for forecasting M&A, with daily jet-movement updates for nearly 70% of the S&P 500. — [BusinessWire press release](https://businesswire.com/news/home/20180426005382/en/Quandl-Launches-Exclusive-Corporate-Aviation-Intelligence-Platform)
- It tracked executives' travel at 1,300 public companies (~70% of the S&P 500) and 3,100 private companies, combining five data sources, several licensed exclusively. — [WatersTechnology](https://www.waterstechnology.com/market-data-data-analytics/data-display-analytics/3608906/quandl-launches-corporate-jet-dataset-for-predicting-ma-activity); [RTL-SDR summary](https://www.rtl-sdr.com/tracking-company-jets-with-ads-b-to-give-an-edge-to-hedge-fund-investors/)
- Vendor-cited example: in January 2017 a Johnson & Johnson jet stayed parked near Actelion's HQ for five days, about one week before the ~$30bn deal was announced. — [BusinessWire](https://businesswire.com/news/home/20180426005382/en/Quandl-Launches-Exclusive-Corporate-Aviation-Intelligence-Platform) **[vendor claim]**
- Nasdaq acquired Quandl on 4 Dec 2018. — [Ivey Quandl profile](https://www.ivey.uwo.ca/media/3784128/quandl-profile.pdf). Whether CAI is still sold under Nasdaq Data Link was not verified.

**Occidental/Anadarko (2019), the canonical live case**
- An Occidental Gulfstream was in Omaha (Berkshire HQ) on Sunday 28 Apr 2019. Bloomberg cited FlightAirMap, and Gordon Haskett analyst Don Bilson sent clients a note citing Quandl jet data. Berkshire disclosed the $10bn preferred-stock investment backing Occidental's Anadarko bid on Tuesday 30 Apr 2019, giving ~2 days' lead. — [Bloomberg 2019-04-29](https://www.bloomberg.com/news/articles/2019-04-29/occidental-jet-flew-to-omaha-over-the-weekend-flight-data-shows); [Gordon Haskett](https://gordonhaskett.com/news/9043968); [BNN Bloomberg](https://www.bnnbloomberg.ca/buffett-backs-occidental-s-bid-for-anadarko-with-us-10b-pledge-1.1251453)
- Press framed it as "a rare victory for hedge funds tracking corporate jets," which implies a low hit rate. — [Yahoo/Bloomberg syndication](https://www.yahoo.com//news/occidental-seen-rare-victory-hedge-080407239.html); [EnergyNow](https://energynow.com/2019/05/occidental-seen-as-a-rare-victory-for-hedge-funds-tracking-corporate-jets)
- Bloomberg feature "Hedge Funds Are Tracking Private Jets to Find the Next Megadeal" (2 Jul 2019). — [Bloomberg](https://brp-prod-bcc.bloomberg.com/news/articles/2019-07-02/hedge-funds-are-tracking-private-jets-to-find-the-next-megadeal) **[NOT OPENED]**
- Trade press notes that tracking corporate planes as an M&A indicator was already popular in the 1990s, companies then began masking their planes, and the data is "noisy and difficult to read." — per search summary of [WatersTechnology](https://waterstechnology.com/node/3608906) **[UNVERIFIED]**

**JetTrack (Bloomberg Enterprise)**
- Ownership coverage: "Every plane by Russell 3000." Location: "Global. Unblocked." History: "10 Years plus historical M&A ownership." Density: 35,000 flights/month. — [Bloomberg JetTrack PDF](https://data.bloomberglp.com/professional/sites/10/JetTrack-Overview_Use-Cases.pdf)
- Stated use cases: quant backtests of historical M&A flight patterns (flight-frequency changes, visits to new locations, multiple planes converging), alerts protecting short positions from takeouts, merger arbitrage, fundamental geography-of-CEO travel, activists tracking PE firms, and proxy fights. — [Bloomberg JetTrack PDF](https://data.bloomberglp.com/professional/sites/10/JetTrack-Overview_Use-Cases.pdf)
- No Indian-issuer coverage is mentioned; the ownership universe is the Russell 3000. — [Bloomberg JetTrack PDF](https://data.bloomberglp.com/professional/sites/10/JetTrack-Overview_Use-Cases.pdf)

**Other academic use of jet data**
- Neudata (21 Jun 2018), "Using corporate jet tracking to identify M&A activity": jet data "can yield signals relating to the likelihood of companies acquiring a target"; details are paywalled. — [Neudata](https://www.neudata.co/intelligence/using-corporate-jet-activity-to-identify-patterson-buyers)
- An academic paper uses corporate jet flights to study private face-to-face meetings between managers and investors (a different use: selective disclosure). — [Lian Fen Lee, Corporate Jets (BU)](https://www.bu.edu/questrom/files/2012/10/Lian-Fen-Lee_Corporate-Jets.pdf) **[NOT OPENED; description from search snippet]**

### Inferences
- The Oxford lead-time result (~61 days to last visit, strongest 1–2 months before) is from n=7 hand-picked cases with no out-of-sample test. Treat it as evidence that the signal exists, not as a calibrated hit rate.
- Both commercial products are US-issuer-centric (S&P 500 / Russell 3000). There is no off-the-shelf equivalent for NSE/BSE issuers, so an India version would have to be built.

### Gaps
- The current status and price of Nasdaq's CAI product were not found.
- No published out-of-sample precision/recall for jet-based M&A prediction was found.

---

## Q1. Aircraft trail in India: DGCA registry, ADS-B/MLAT coverage, AAI/non-scheduled data, legal issues

### Takeaway
Jet ownership in India is traceable, though with effort. DGCA registration data has been analysed by journalists (197 business-jet registrations and 90 de-registrations, 2010–2025), and big groups operate through dedicated NSOP subsidiaries, often with GIFT City lessors. However, I found no machine-readable public DGCA register with owner search, no India coverage statistics for OpenSky/ADS-B Exchange, and no Indian case where jet tracking front-ran a deal. Group-level ownership also makes attribution to a specific listed entity hard. The de-registration and repossession trail, a distress signal, may be more useful than flight tracking.

### Cited Findings
**Ownership / registry**
- Aggam Walia (e-leak Substack, 3 Jun 2026) analysed DGCA registration data for private/non-scheduled jets (turboprops and helicopters excluded). — [A Jetocracy Rises](https://aggam.substack.com/p/a-jetocracy-rises)
  - 2010–2025: 197 registrations, 90 de-registrations, net +107. By period: net 34 (2010–13), 12 (2014–20), then a surge in 2020–25; six groups account for 56% of post-COVID net additions.
  - Adani: 7 post-COVID registrations, 0 de-registrations. Operator Karnavati Aviation runs 9 business jets; 5 of the 7 post-COVID jets are owned by GIFT City IFSC entities.
  - Reliance Industries: 7 registrations and 1 de-registration post-COVID, fleet of 13, mostly operated by Reliance Commercial Dealers. Two jets are owned via a GIFT City entity and leased to Reliance Commercial Dealers; at least three appeared leased from overseas lessors at registration.
  - Anil Ambani: Reliance Transport & Travels, fleet of 4 (VT-OMM 2016, VT-VIV 2023).
  - Torrent/Zydus: Zest Aviation (50:50 JV), fleet of 6.
  - Other NSOPs named: VSR Ventures, Indo Pacific Aviation, EHA Aviation, Siddhant Commercials, Rithwik Projects, Saffron Strokes.
  - Tata, Bajaj, JSW and Vedanta are not covered in the article.
  - The article links DGCA's NSOP operator list (dgca.gov.in digigov-portal ns-oper.pdf) and uses MCA filings for ownership. It does not publish its underlying dataset or method.
- Registration does not establish legal ownership: per the DGCA CAR, registration "in no way establishes the legal ownership of an aircraft." Registration applications use Form CA-28 on the eGCA portal, and owners must notify DGCA when ownership changes. — [DGCA CAR Section 2 Series F Part I (hosted by IFSCA)](https://ifsca.gov.in/Document/Developments/CAR_Section_2_Airworthiness_Series_F_Part_I_Issue_II_regarding_RegistrationDe_registration_of_aircraft.pdf)
- Third-party registries (airport-data.com) have VT-mark pages, but the owner field is inconsistent. For example, VT-IGT lists IndiGo while VT-EUM has a blank owner. — [airport-data VT-IGT](https://airport-data.com/aircraft/VT-IGT); [airport-data VT-EUM](https://airport-data.com/aircraft/VT-EUM)
- Example of a registry trail revealing distress: in April 2026 VistaJet moved to repossess two Bombardier jets leased to Anil Ambani's Reliance Transport & Travels. Reports said DGCA was in the final stages of approving the request, while Reliance denied any payment default. — [Free Press Journal](https://www.freepressjournal.in/india/vistajet-moves-to-reclaim-two-bombardier-jets-leased-to-anil-ambanis-rttl-reliance-subsidiary-to-be-left-with-only-two-aircraft); [Billionaires.Africa, 22 Apr 2026](https://www.billionaires.africa/2026/04/22/vistajet-moves-to-repossess-indian-billionaire-anil-ambanis-bombardier-jets/)
- Mukesh Ambani's Boeing 737 MAX 9 BBJ (~₹1,000 crore) was reportedly re-registered in India as VT-AKV on 12 Sep 2024. Its pre-delivery history (test flights Basel/Geneva/Luton) was reconstructed from FlightAware. One report says privacy measures limit public tracking of the jet on Flightradar24. — [India.com](https://www.india.com/business/inside-details-of-mukesh-ambani-rs-1000-crore-private-jet-with-twin-engines-luxurious-interiors-its-special-because-7549967/) **[UNVERIFIED; attribution from search snippet]**
- Related articles seen but not read: Business Standard, "India's private skies under scrutiny as charter flights get busier" (Feb 2026), [link](https://www.business-standard.com/industry/aviation/india-s-private-skies-under-scrutiny-as-charter-flights-get-busier-126020501130_1.html); ThePrint, "Who are India's private jet operators" (2026), [link](https://theprint.in/theprint-essential/who-are-indias-private-jet-operators-ajit-pawars-aircraft-was-owned-by-a-top-player/2839027); Cyril Amarchand Mangaldas client alert on "Bharatiya Vayuyan Niyam 2026" (Nov 2026; new aircraft rules), [PDF](https://www.cyrilshroff.com/wp-content/uploads/2026/11/Client-Alert-Bharatiya-Vayuyan-Niyam-2026.pdf). **[NOT OPENED]**

**ADS-B / MLAT coverage over India**
- ADS-B Exchange does not filter aircraft on request: any broadcasting aircraft within coverage is shown. MLAT needs at least 4 feeders, and low-altitude aircraft may need feeders within a few miles. — [ADS-B Exchange FAQ](https://www.adsbexchange.com/?p=18862)
- AirNav RadarBox claims India is "completely covered" for ADS-B (self-promotional). Its India station list shows multiple New Delhi and Bhubaneswar stations with ~69–96% coverage figures. AirNav also says it blocks some military and private-jet tracking. — [RadarBox blog](https://www.radarbox.com/blog/airnavradarbox-highlights-impressive-global-ads-b-coverage); [AirNav India stations](https://www.airnavradar.com/stations/country/india) **[vendor claims]**
- AAI operates its own ADS-B ground stations (including around Mumbai and Delhi) and uses space-based ADS-B over the oceanic parts of the Mumbai, Chennai and Kolkata FIRs. These are ATC systems, not public feeds. — [ICAO APAC IP09 Surveillance activities in India (2025)](https://www.icao.int/sites/default/files/APAC/Meetings/2025/2025%20SURICG10/4-Information%20Papers/IP09_IND-AI.8-Surveillance-activities-in-India.pdf); [ICAO IP24 space-based ADS-B (2021)](https://www.icao.int/sites/default/files/APAC/Meetings/2021/2021%20CNS%20SG%2025/4-Information%20Papers/IP24_IND-AI.6.2-Implementation-of-Space-based-ADS-B-Surveillance-for-the-Oceanic-Regions-of-Indian-FIRs.pdf)
- OpenSky's 2025 report adds ADS-C satellite data to cover oceanic and remote gaps. No India-specific receiver count was found. — [OpenSky Report 2025 (arXiv)](https://arxiv.org/html/2505.06254v1)
- The Oxford study itself restricted M&A tests to European targets because only there did OpenSky have dense low-altitude coverage. India was not tested. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)

**Legality of receivers / tracking in India**
- A non-official blog states that receiving broadcast signals (FM, ADS-B, weather satellites) is legal in India and that a WPC amateur licence is needed only to transmit. — [Zbotic blog](https://zbotic.in/sdr-getting-started-hackrf-and-rtl-sdr-projects-india/) **[UNVERIFIED, non-authoritative]**
- On an Indian forum, one feeder host reports getting a free Flightradar24 receiver without a ham licence; another user warns Customs may withhold imported receivers. — [TechEnclave thread](https://techenclave.com/t/is-anyone-hosting-an-ads-b-receiver-from-flightradar24-com/264957) **[anecdotal]**

### Inferences
- Indian conglomerates hold jets at group level, e.g. Karnavati Aviation (Adani) and Reliance Commercial Dealers (RIL). A flight therefore maps to a promoter group, not to one of several listed group companies (Adani has many listed entities). This weakens the clean buyer-to-target mapping of the Oxford design. Mapping VT- marks to operators to MCA CINs to listed entities is a one-time manual job.
- GIFT City IFSC lessor structures and foreign-registered BBJs (e.g. a San Marino-registered 737 per Aggam) add obfuscation similar to the US LLC/offshore patterns the Oxford paper measured (>68% of business jets).
- The higher-value Indian aircraft signal may be DGCA de-registration/repossession filings (lessor actions), which flag promoter or corporate financial stress. The VistaJet–RTTL episode is an example. Lead time vs exchange disclosure is unknown.
- Pragmatic India design: (1) build a VT-mark to group to listed-entity map from DGCA NSOP lists, MCA filings and journalist analyses; (2) use ADS-B Exchange (unfiltered) historical data for Indian ICAO hex codes; (3) define "events" as landings near non-HQ industrial clusters or target HQs, multi-jet convergence, or new foreign destinations; (4) backtest against NSE/BSE M&A, fund-raise and JV announcements. Expect a small sample. Indian M&A is often intra-group or with foreign PE, whose jets are not VT-registered.

### Gaps
- No official machine-readable DGCA aircraft register with owner search was located (eGCA appears oriented to applicants). Whether a public owner-search exists could not be confirmed. The DGCA NSOP PDF could not be fetched (the URL resolved to the DGCA home page).
- No OpenSky/ADS-B Exchange receiver counts or low-altitude coverage maps for Indian airports (BOM, DEL, AMD, BLR, Jamnagar, Mundra) were found. Coverage at smaller industrial airstrips is unknown.
- AAI non-scheduled movement data by airport/operator: no public dataset was found in this research.
- No Indian news or academic case was found where jet tracking preceded a corporate announcement.
- The legal status of receive-only ADS-B equipment under the Telecommunications Act 2023 (which I believe replaced the Indian Wireless Telegraphy Act 1933) was not verified.

---

## Q2. Ships/ports: AIS coverage, port statistics, company terminal imports

### Takeaway
Free AIS for commercial quant use in India is restricted. Global Fishing Watch is non-commercial (CC BY-NC 4.0), AISHub requires contributing your own receiver feed, and MarineTraffic's terms were not verified. Paid Kpler data is already used by Bloomberg/Reuters to track Reliance's crude imports, and the Jan-2026 episode shows AIS destinations can mislead. Official port statistics are monthly and cover only major ports, so AIS's lead over Adani Ports' monthly updates or Coal India data is days to weeks at best.

### Cited Findings
- **Kpler / Reliance Jamnagar (Jan 2026):** Bloomberg, citing Kpler, reported three tankers with ~2.2m barrels of Urals crude heading to Jamnagar. — [Bloomberg 2026-01-02](https://www.bloomberg.com/news/articles/2026-01-02/tankers-laden-with-russian-oil-sail-toward-reliance-refinery)
  - Reliance called it "blatantly untrue," saying it had received no Russian crude in the prior ~3 weeks and expected none in January 2026. — [Business Standard, 6 Jan 2026](https://www.business-standard.com/companies/news/reliance-denies-russian-crude-shipments-jamnagar-refinery-126010600124_1.html)
  - A follow-up reported that a cargo earlier linked to Reliance discharged elsewhere. — [Bloomberg 2026-01-06](https://www.bloomberg.com/news/articles/2026-01-06/russia-oil-cargo-earlier-linked-to-reliance-discharges-elsewhere); [gCaptain](https://gcaptain.com/russia-oil-cargo-earlier-linked-to-reliance-discharges-elsewhere)
  - Kpler data showed Reliance was the largest buyer of Russian crude for most of 2024–25, with Russian barrels >40% of the plant's imports Jan–Nov 2025. — per [Business Standard](https://www.business-standard.com/companies/news/reliance-denies-russian-crude-shipments-jamnagar-refinery-126010600124_1.html) / Bloomberg reporting
- **Global Fishing Watch:** APIs are for non-commercial use only, under the CC BY-NC 4.0 licence. The website may not be scraped; bulk/API access is for registered users. Port-visit events are available via the Events API. — [GFW API licence & rate limits](https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/license-rate-limits); [GFW FAQ on APIs](https://globalfishingwatch.org/faqs/what-vms-and-ais-data-can-i-get-from-global-fishing-watch-apis/); [GFW ports & voyages](https://globalfishingwatch.org/research-project-ports-and-voyages/)
- **AISHub:** free aggregated data only if you contribute a raw AIS feed meeting quality thresholds. Contributors may not submit data scraped from public AIS services. — [AISHub join-us](https://aishub.net/join-us)
- **Official port statistics:** the Ministry of Ports, Shipping & Waterways publishes monthly "Cargo handled at Major Ports" PDFs sourced from Port Data Management Portal 2.0 (PDMP 2.0), with provisional/advance estimates. Example: the July 2026 report gives Apr–Jul 2026-27 cumulative traffic of 312.95 MMT. — [Shipmin July 2026 PDF](https://www.shipmin.gov.in/sites/default/files/Cargo%20handled%20at%20Major%20Ports%20July%202026.pdf)

### Inferences
- "Major ports" (government port authorities) exclude private/state "non-major" ports such as Adani's Mundra. Ministry data therefore does not directly measure Adani Ports volumes; AIS port calls at Mundra/Hazira/Dhamra etc. would be needed. That is commercial-licence territory (Kpler, Spire, MarineTraffic). I'm fairly confident Mundra is a non-major port, but this was not checked in this research.
- AIS destination fields are captain-entered and can change near India, as the Reliance episode shows. Robust signals should use actual port-call/berth events, not declared destinations.
- For a private algorithm the realistic free route is your own AIS receiver near a port, then contributing to AISHub for wider data. Commercial use of AISHub data should be checked against its terms.

### Gaps
- MarineTraffic/VesselFinder terms on scraping and commercial reuse were not verified.
- Adani Ports' monthly business-update timing and the lead of AIS over it were not researched. No Indian study measuring AIS lead time over port or company volume releases was found.
- Coal/iron ore/LNG terminal-level free data (e.g. Petronet Dahej, JSW Jaigarh) was not found.

---

## Q3. Environmental clearances (Parivesh) and State Pollution Control Board consents

### Takeaway
Parivesh holds company-named EC grant letters and EAC minutes with explicit capacity changes, e.g. Ambuja Cements grinding unit 2.4→4.0 MTPA, Prakash Industries steel/power expansion, Kalyani Ispat, Ambica Steels. In principle this is a months-to-years lead on capex and capacity. However, public access to Parivesh 2.0 agendas/minutes has reportedly been curtailed, bulk download is unconfirmed, and no study links EC filings to Indian stock returns. It is probably one of the least-used trails.

### Cited Findings
- Parivesh is where details of Environmental, Forest, Wildlife and CRZ clearances are published (MoEFCC). — [MoEFCC permits/authorisations doc](https://moef.gov.in/uploads/2024/05/xiii-concessions-permits-or-authorizations.pdf)
- Company-named signed EC certificates are hosted as PDFs at predictable paths. — e.g. [Prakash Industries EC](https://parivesh.nic.in/certificates/Prakash_Industries_Limited/2/5698300/IA_CG_IND1_431300_2023_5698301_-signed.pdf); [Kalyani Ispat EC](https://parivesh.nic.in/certificates/_KALYANI_ISPAT_LIMITED/2/14547185/IA_CG_IND1_446851_2023_14547196_-signed.pdf); [Ambica Steels EC](https://parivesh.nic.in/certificates/_AMBICA_STEELS_LIMITED/2/14318610/IA_UP_IND1_446751_2023_14318613_-signed.pdf)
- EAC meeting minutes (2022–2023) on environmentclearance.nic.in record project location, capacity change, category and EC validity. Examples per search summary include a Shree Cement unit and an Ambuja Cements grinding-unit expansion from 2.4 to 4.0 MTPA. — [EAC 22nd meeting minutes](https://environmentclearance.nic.in/writereaddata/Form-1A/Minutes/1102202338863206ApprovedMinutesof22ndEAC.pdf); [EAC 9th meeting, Jul 2022](https://environmentclearance.nic.in/writereaddata/Form-1A/Minutes/2507202216805870ApprovedMinutesof9thEACMeetingheldonJuly14-15,2022.pdf) **[specific company examples from search summary, not verified page-by-page]**
- Parivesh "Track your proposal": search by proposal number or single-window number for proposals received on or after 5 Sep 2022. Internal communications, EDS/ADS raised to the proponent, and defence proposals are not publicly visible. — [Track Your Proposal manual](https://environmentclearance.nic.in/writereaddata/UserManual/TrackYourProposal.pdf)
- Legacy public search pages exist, e.g. EC granted: environmentclearance.nic.in/onlinesearch.aspx?pid=ecg, and proposal search: environmentclearance.nic.in/searchproposal.aspx. — [EC granted search](https://environmentclearance.nic.in/onlinesearch.aspx?pid=ecg); [proposal search](https://environmentclearance.nic.in/searchproposal.aspx)
- A Scroll report quotes an official saying the general public cannot access agendas/minutes of the FAC, EAC or new wildlife proposals because Parivesh 2.0 was "aligned with the RTI Act." This conflicts with the EAC minutes that are publicly downloadable from the legacy site. — [Scroll](https://amp.scroll.in/latest/1047763/scroll_in) **[UNVERIFIED: secondhand via search snippet; page returned 403; date unknown]**
- Tamil Nadu's OGD portal lists an "Environmental Clearance Granted – Parivesh 2.0" dataset (fields/format not checked). — [tn.data.gov.in](https://tn.data.gov.in/catalog/environmental-clearance-granted-parivesh-20)
- **State PCBs:** Odisha SPCB processes CTE applications online and offers a download section for CTE licences valid ≥5 years. It also publishes "Particulars of recipients of... permits" including "Consent to Establish granted" (the snippet seen covered 2013-14). No Gujarat PCB public grant list was found. — [OSPCB CTE page](https://ospcboard.odisha.gov.in/divisions/consent-management-division/consent-to-establish/)

### Inferences
- The EC→CTE→CTO sequence gives an ordered timeline: ToR application, EAC appraisal, EC grant, state CTE, then CTO at commissioning. In principle this front-runs capex announcements, capacity-addition guidance and commissioning press releases. It is especially relevant for cement, steel, chemicals, mining, ports and power, sectors where listed small/mid caps file EC proposals well before investors focus on them.
- Because certificate PDFs carry company names in the URL path, a crawler of new certificate URLs plus PDF parsing of capacity fields is feasible without logins. Rate limits and terms must be respected, and the Parivesh 2.0 RTI-alignment restriction may limit agendas/minutes.
- Uniqueness: no evidence was found of systematic investor or broker use, so this is likely one of the less commoditised trails.

### Gaps
- No study or reported case links EC/ToR filings to Indian stock moves or measures lead time vs company announcements.
- Parivesh 2.0 bulk download, API, terms of use and CAPTCHA status were not confirmed. History depth (legacy portal since ~2014?) was not verified.
- State PCB portals vary (XGN-based in some states). Machine-readable CTE/CTO lists were only partly confirmed (Odisha).

---

## Q4. Government procurement: GeM, CPPP, defence, railways (IREPS), state tenders

### Takeaway
Award data from Indian procurement portals is mostly CAPTCHA-gated. That applies to the GeM bid search, CPPP award notices and GePNIC state portals, and reportedly to the CPPP tender list since an Oct-2026 redesign. Under the no-CAPTCHA constraint, systematic "tender win before exchange disclosure" scraping is largely off-limits. Defence DAC "AoN" approvals are public (PIB) and lead firm orders by months to years, but they are already heavily commoditised in Indian market media.

### Cited Findings
- GeM covers the full cycle "from seller registration and product listing to bidding, contract award, order fulfilment and payment." No official open-data or award API was found. — [GeM About Us](https://gem.gov.in/aboutus)
- Third-party scraper maintainers say GeM's portal and the CPPP GeM slice are CAPTCHA-gated. They say CPPP and GePNIC award notices are "captcha-protected — not covered," and that eprocure.gov.in moved its tender list to a new app "encrypted and behind a captcha" on 28 Oct 2026. Another listing claims an organisation-based CPPP listing with no CAPTCHA, so the listings conflict. — [Apify GeM scraper](https://apify.com/automation-lab/gem-global-tender-scraper); [Apify CPPP scraper](https://apify.com/jungle_synthesizer/india-eprocure-tender-scraper) **[UNVERIFIED vendor statements]**
- The CPPP overview says archived tenders are in the public domain, searchable by keyword, location, value, organisation and tender type. — [CPPP Overview (CBSE-hosted)](https://www.cbse.gov.in/cbsenew/documents/CPPP_Overview.pdf)
- Contract-win price reactions in India (anecdotal): Ashoka Buildcon traded +2.42% midday on a ~₹193 crore award (Nov 2024), and Protean eGov rose ~6% on a ₹100 crore Bima Sugam contract. — [Business Standard](https://www.business-standard.com/markets/news/rs-193-cr-contract-win-lifts-ashoka-buildcon-share-3-key-details-here-124112800398_1.html); [Groww](https://groww.in/blog/protean-e-gov-wins-100-crore-bima-sugam-contract)
- US evidence: strategies based on firms securing large government contracts earn positive cumulative returns, and contract size predicts long-term returns. — [Pyun, Economics Letters 2025](https://ideas.repec.org/a/eee/ecolet/v252y2025ics0165176525001727.html)
- Defence: DAC AoN is an "in-principle approval, not a confirmed order." AoN-to-revenue can take "up to 3–5 years." Brokers (Motilal Oswal) flag AoN-to-firm-order conversion as the key monitorable for HAL/BEL/BDL. — [Upstox](https://upstox.com/news/market-news/stocks/bharat-electronics-hal-beml-defence-stocks-in-spotlight-as-centre-clears-2-12-lakh-crore-procurement-proposals/article-202419/); [Angel One](https://www.angelone.in/news/stocks/dac-clears-79-000-crore-defence-orders-when-will-hal-bel-and-mazagon-dock-see-revenue) **[single media estimate]**; [Business Standard on Motilal Oswal](https://www.business-standard.com/markets/news/3-3-trillion-defence-approvals-lift-visibility-motilal-oswal-backs-psus-bel-bdl-hal-defence-sector-stocks-dac-125123000209_1.html)

### Inferences
- SEBI LODR requires listed companies to disclose material orders promptly, so the window between portal award publication and exchange filing is probably short (hours to days). That makes award scraping more valuable for small/micro caps where awards are below materiality thresholds and never individually disclosed: a cumulative order-inflow nowcast rather than an event signal.
- Tender *publication* (not award) data, such as L1 bidder lists in technical/financial bid-opening summaries, could give lead time. Those pages are also largely behind CAPTCHA per the above.

### Gaps
- IREPS (railways): no information was found on public, no-login access to awarded contracts. Search returned nothing relevant.
- No Indian academic event study of government contract awards was found.
- Official terms of use for eprocure.gov.in and GeM regarding automated access were not found.

---

## Q5. Certifications: BIS, WPC/ETA, BEE, ARAI/ICAT homologation, CDSCO, USFDA

### Takeaway
Certification trails are well known to lead product launches by weeks: BIS listings for phones, and ARAI homologation documents for vehicles, which Indian auto media mine routinely. For Indian equities the most relevant are (a) homologation leaks for Mahindra, Tata Motors, Maruti etc., partly commoditised via Rushlane/91wheels/Autocar; (b) CDSCO SEC recommendations, published as PDFs naming companies, which are advisory and with unknown price impact; and (c) USFDA inspection outcomes, where stocks typically fall 2–5% on Form 483 disclosures.

### Cited Findings
- **BIS:** phones routinely appear on the BIS site before Indian launch. Examples: Xiaomi 18T cleared BIS on 11 Nov 2026; Samsung Galaxy S27 got BIS ahead of an expected January 2027 launch; the Jio Phone 5G (Reliance Jio) BIS listing was spotted pre-launch. Media caution that BIS "does not confirm an official launch date." — [Smartprix](https://www.smartprix.com/bytes/xiaomi-18t-clears-bis-certification-hinting-at-an-india-launch/); [91mobiles](https://www.91mobiles.com/hub/samsung-galaxy-s27-bis-certification-india/); [Digit](https://www.digit.in/news/mobile-phones/jio-phone-5gs-bis-certification-spotted-hinting-at-an-impending-india-launch-66340.html)
- **ARAI homologation:** homologation certifies roadworthiness before commercial launch and is done by ARAI. Leaked homologation documents have revealed Mahindra BE 6 / XEV 9e new variants and the Mahindra Veero pickup (new design, multiple variants, expected launch 16 Sep). The Thar EV was also reported homologated. — [Rushlane BE6/XEV9e](https://www.rushlane.com/mahindra-be-6-and-xev-9e-new-variants-homologated-details-12526747.html); [Rushlane Veero](https://www.rushlane.com/mahindra-veero-pickup-truck-homologated-gets-bolero-suvs-engine-12506104.html); [91wheels Thar EV](https://www.91wheels.com/news/mahindra-thar-ev-homologated-as-the-off-roader-goes-electric)
- Tesla's Model 3/Y homologation in India was reported in March 2025. Earlier, homologated Tesla models were visible on the government "Vahan Sewa" portal. — [Autocar India](https://www.autocarindia.com/car-news/tesla-model-3-model-y-homologation-initiated-in-india-434854); [Autocar India (earlier)](https://www.autocarindia.com/car-news/tesla-inches-closer-to-a-launch-in-india-421906)
- **CDSCO SEC:** recommendations are published per therapeutic committee as dated PDFs, e.g. Endocrinology & Metabolism 10.06.2026, Antimicrobial 10.02.2026, Nephrology 13.05.2026. They name companies; examples include a Sun Pharma BE/Phase III waiver justification and a Sun Pharma delafloxacin Phase III protocol. SEC recommendations are advisory; CDSCO takes the final decision. — [CDSCO SEC page](https://cdsco.gov.in/opencms/opencms/en/Committees/SEC/); [SEC guidance doc](https://www.cdsco.gov.in/opencms/export/sites/CDSCO_WEB/Pdf-documents/New-Drugs/01-GUIDANCE-DOCUMENTS-ON-FOR-SEC.pdf); [example recommendations PDF](https://cdsco.gov.in/opencms/resources/UploadCDSCOWeb/2018/UploadCommitteeFiles/Recommendations%20Endocrinology%20Metabolism%2010.06.2026.pdf)
- **USFDA Form 483 reactions (India):**
  - Sun Pharma Halol (8 observations): fell up to 1.99% intraday to ₹1,655.05 on 16 Jun 2025. — [Business Standard](https://www.business-standard.com/markets/news/sun-pharma-share-slips-2-as-usfda-flags-8-observations-for-halol-facility-125061600177_1.html)
  - Dr Reddy's Hyderabad (5 observations): ~−2% in Sep 2025. — [Business Standard](https://www.business-standard.com/markets/news/dr-reddys-shares-fall-as-usfda-flags-hyderabad-plant-with-5-observations-125091500582_1.html)
  - Natco Chennai (7 observations): >−2% in Nov 2025, pared to −0.5%. — [Business Standard](https://www.business-standard.com/markets/news/natco-pharma-shares-drop-as-chennai-plant-receives-usfda-observations-125112400174_1.html)
  - Alembic Vadodara (1 observation): ~−3% in Mar 2025. — [Business Standard](https://business-standard.com/markets/news/alembic-pharma-down-3-on-getting-usfda-observation-for-its-vadodara-plant-125031000167_1.html)
  - Aurobindo Unit VII: ~−5%. — [Trade Brains](https://tradebrains.in/why-did-aurobindo-pharma-shares-fall-5-today-heres-the-reason/)

### Inferences
- BIS/WPC listings mostly concern unlisted foreign handset brands. Indian-equity relevance is indirect: EMS makers such as Dixon (volume proxy) and Reliance/Jio devices. The value of BEE star-rating registrations (Voltas, Blue Star, Havells model launches) is plausible but untested.
- Homologation is the most investable certification trail for Indian autos (new model and variant pipeline weeks before launch). It is already surfaced by auto media, so the edge is in systematic, timestamped capture rather than discovery.
- CDSCO SEC PDFs could front-run company press releases on Indian approvals (e.g. new drug/biosimilar approvals). Price impact for large caps is likely small; for small pharma names with single-product dependence it may matter.
- Form 483 news reaches the market via company LODR disclosure. Any "trail" edge would need FDA-side public data (FDA inspection classification database, warning letters, import alerts), which was not researched here.

### Gaps
- WPC/ETA certificates (Saral Sanchar/DoT) and BEE star-label databases: access, CAPTCHA and history not researched.
- ICAT/ARAI do not appear to publish homologation lists publicly. Leaks reach media through unofficial channels, and the mechanism was not verified.
- No India event study of CDSCO SEC recommendations or USFDA EIR/OAI classifications vs stock returns was found. Only anecdotal press reports exist.

---

## Q6. High-frequency administrative data: Vahan, GST/e-way bills, Grid-India power, coal

### Takeaway
Vahan is the most commoditised Indian alt-data trail. Brokers (ICICI Securities, PL Capital, Nomura) publish monthly Vahan-vs-wholesale analyses, and auto media report Vahan numbers routinely. Grid-India daily PSP reports and CEA daily plant-level coal-stock reports are free and machine-fetchable by URL pattern. GST/e-way bill data is public only in aggregate, with no company-level data. The edge in these trails is speed and granularity (daily, state, RTO, fuel), not access.

### Cited Findings
**Vahan**
- Vahan provides vehicle registration data at daily resolution for each state. — [Transport-data CKAN](https://ckan.transport-data.org/dataset/vahan-vehicle-registrations-india)
- Brokers use Vahan routinely:
  - ICICI Securities' monthly auto volume report (Feb 2026) cited Vahan retail of ~24.1 lakh units, up ~25% YoY. — [ICICI Direct Feb-26 PDF](https://www.icicidirect.com/mailcontent/idirect_monthly_autovolumes_feb26.pdf)
  - PL Capital cited Hero's Vahan registrations of 2,91,732 (retail decline while wholesale was strong). — [PL Capital Jan-2026 PDF](https://plindia.com/ResReport/Automobiles-2-1-26-PL.pdf)
  - PL cited Maruti's Feb-2026 PV Vahan registrations of 154.5k, +28% YoY. — [PL monthly update via InvestmentGuruIndia](https://investmentguruindia.com/newsdetail/monthly-update-on-automobiles-by-aditya-jakhotia-research-analyst-pl-capital763247) **[attribution from search summary]**
  - Nomura flagged ~58,000-unit channel stock build from the wholesale-vs-retail gap. — [Autocar Pro](https://www.autocarpro.in/analysis/september-auto-sales-seen-strong-as-festive-demand-low-base-lift-volumes-134977?amp=1)
- Trade press routinely reports Vahan monthly, e.g. "October PV registrations approach half a million." — [Autocar Pro](https://www.autocarpro.in/news/october-pv-registrations-approach-half-a-million-shows-vahan-data-135624)
- Caveat raised by a brokerage: Vahan "has yet to fully capture the true extent of festive demand due to reporting delays." — per search summary of the above broker reports **[UNVERIFIED exact source]**
- MoRTH's bulk data-sharing policy priced commercial access to Vahan and Sarathi bulk data at ₹3 crore/year. — [ORF assessment](https://www.orfonline.org/research/an-assessment-of-the-bulk-data-sharing-policy-of-the-ministry-of-road-transport-and-highways-59267). The current status of that policy was not verified.
- Open-source scrapers exist:
  - A Selenium/ChromeDriver-based scraper outputs Excel for a date range. — [GitHub abhishekkumarai/vahan_parivahan_scrape](https://github.com/abhishekkumarai/vahan_parivahan_scrape)
  - A Playwright scraper with an MCP server iterates axis combinations across all states into SQLite. — [Glama listing](https://glama.ai/mcp/servers/jf85u5ijn0)
  - One project notes its Vahan scraper "runs locally due to geo-restrictions on GitHub runners," which suggests blocking of non-Indian IPs, and cites a 1–2 month reporting delay. — [EV bus tracker](https://ev-bus-tracker.pages.dev/registrations/)
  - India Data Portal hosts a "VAHAN vehicle registrations by maker" resource. — [India Data Portal CKAN](https://ckandev.indiadataportal.com/dataset/vehicle-registrations/resource/fdbcf474-cef2-474c-993f-00c18134bfc8)
- Data-quality critique of Vahan exists. — [Down To Earth, "Driving on broken data"](https://www.downtoearth.org.in/air/driving-on-broken-data-why-indias-clean-air-and-ev-push-cannot-outrun-vahans-cracks) **[NOT OPENED]**

**Power / coal**
- Grid-India (NLDC) daily PSP PDFs are archived by fiscal year and month with date-based filenames, e.g. `.../PSP Report/2023-2024/June 2023/07.06.23_NLDC_PSP.pdf`. Contents include all-India and regional energy met, peak demand met, shortage, hydro/wind/solar generation, frequency profile and state-wise supply. — [Grid-India PSP 07.06.23](https://report.grid-india.in/ReportData/Daily%20Report/PSP%20Report/2023-2024/June%202023/07.06.23_NLDC_PSP.pdf); [Grid-India PSP 11.06.22](https://report.grid-india.in/ReportData/Daily%20Report/PSP%20Report/2022-2023/June%202022/11.06.22_NLDC_PSP.pdf)
- CEA publishes monthly provisional/revised PSP (energy and peak). — [CEA PSP Aug-2026 Energy](https://cea.nic.in/wp-content/uploads/power_supply/2026/08/PSP_August26_Provisional_Energy.pdf)
- CEA Daily Coal Stock Reports on the National Power Portal are plant-by-plant tables. Fields: capacity (MW), normative stock days, actual stock by source, daily receipts, requirement at 85% PLF, consumption, PLF, and "critical" flags with remarks. Examples range Jan 2025–Sep 2026. — [NPP dailyCoal 2026-09-02](https://npp.gov.in/public-reports/cea/daily/fuel/02-09-2026/dailyCoal1-2026-09-02.pdf)

**GST / e-way bills**
- Only aggregate use was found: administrative GST data is being used in India's updated official statistics. No company-level e-way bill data was found in public sources. — [Whalesbook on MoSPI](https://www.whalesbook.com/news/English/economy/Indias-Mospi-Uses-Alternative-Data-for-Real-Time-Economic-Insights/6a066510e125a601ebd8d745) **[low-quality aggregator]**

### Inferences
- Vahan maker-level daily data lets you nowcast monthly retail before OEMs report wholesale on the 1st of the following month (lead of 1–30 days). Because brokers publish the same analysis, alpha is likely in finer cuts: EV share by maker (Ola Electric, Ather, TVS, Bajaj), state/RTO-level shifts, tractor and CV sub-segments, and intra-month run-rate, rather than in the headline monthly number.
- CEA plant-level coal stock and receipts plus Grid-India generation give daily proxies for NTPC/Tata Power/JSW Energy PLFs and Coal India offtake, ahead of monthly company or ministry releases. These are widely watched by sell-side power analysts (inference; usage evidence not collected).
- Company-level GST/e-way bill data is confidential taxpayer data and not legitimately accessible. Only aggregate monthly collections and e-way bill counts are usable (macro, not stock-specific).

### Gaps
- Whether the Vahan dashboard currently uses a CAPTCHA or rate limits: not confirmed (scraper READMEs are silent). Geo-restriction is suggested but unverified.
- Ministry of Coal daily production/despatch dashboard: not located in this research.
- No academic study measuring Vahan's predictive power for Indian auto stock returns was found.

---

## Q7. Trademark/patent filings, domains, app rankings/reviews, job postings

### Takeaway
IP India's trademark public search is CAPTCHA-protected (numeric CAPTCHA), so automated querying is off-limits. The IPO Journal (weekly publications) and IP dashboards are the compliant route. App-download data for Zomato/Eternal, Swiggy, Paytm and Nykaa is commercially sold (Sensor Tower) and already used in brokerage notes (Bernstein). Naukri JobSpeak is aggregate only. Company-level job-posting scraping faces ToS barriers (LinkedIn/Naukri), not researched in depth.

### Cited Findings
- The IP India trademark public search (tmrsearch.ipindia.gov.in) uses a numeric-only CAPTCHA with audio/refresh options. — [TMR public search](https://tmrsearch.ipindia.gov.in/tmrpublicsearch/)
- The IPO Journal portal lists Trade Marks, Patent, Design and GI journals. IP India also publishes IP dashboards and month-wise application statistics. — [IPO Journal](https://search.ipindia.gov.in/IPOJournal); [IP dashboards](https://www.ipindia.gov.in/ip-dashboards); [Month-wise applications](https://www.ipindia.gov.in/resource/month-wise-applications)
- Patent public search: [iprsearch.ipindia.gov.in](https://iprsearch.ipindia.gov.in/publicsearch) (CAPTCHA status not checked).
- **Apps:**
  - Sensor Tower (2024): Zomato and Swiggy lead food apps by MAU but are losing share to Blinkit (16%) and Zepto (13%). — [Sensor Tower blog](https://sensortower.com/blog/indias-food-apps-deliver)
  - Bernstein's view, based on app downloads and engagement, gave Zomato an over-60% share of new downloads vs Swiggy's 40%. — [Inc42](https://inc42.com/?p=439669) (date not shown)
  - India app downloads rebounded to 25.5bn in 2025 (Sensor Tower). — [TechCrunch, 21 Jan 2026](https://techcrunch.com/2026/01/21/indias-app-downloads-rebounded-to-25-5-billion-in-2025-fueled-by-ai-assistants-and-microdrama-boom/)
- **Jobs:** Naukri JobSpeak index (base July 2008 = 1,000) draws on >150,000 clients and 80 lakh+ new job mandates per year, excluding gig, hyperlocal and campus hiring. Readings: Jan 2026 = 2,637 (+3% YoY), Feb 2026 = 3,233 (+12% YoY), Oct 2026 = 2,836 vs 2,480 (Diwali base effect). — [Naukri Oct-2026](https://www.naukri.com/blog/naukri-jobspeak-white-collar-hiring-grows-14-in-october-manufacturing-roles-lead/); [Naukri Feb-2026](https://www.naukri.com/blog/naukri-jobspeak-it-hiring-shows-meaningful-recovery-and-ai-momentum-continues-white-collar-market-posts-12-yoy-growth-in-february-2026/); [Naukri Jan-2026](https://naukri.com/blog/naukri-jobspeak-white-collar-hiring-opens-2026-with-3-yoy-growth-driven-by-non-it-sectors-and-fresher-hiring/)

### Inferences
- Trademark journal publication happens weeks to months after filing, so the CAPTCHA-free journal route loses some lead time vs live search. It still precedes many product or brand launches. The Mahindra/Tata EV naming pattern is a candidate case study (unverified).
- App-store public rank charts and review counts (free) can proxy relative momentum, e.g. Blinkit vs Zepto vs Swiggy Instamart, for Eternal and Swiggy. Paid panel data (Sensor Tower/data.ai) is commoditised among institutions.

### Gaps
- .in domain registrations: not researched. NIXI WHOIS access and privacy were not checked.
- Company-level job postings: LinkedIn/Naukri terms and legal precedent in India not researched. No India study links job postings to returns.
- No India study links trademark/patent filings to subsequent announcements or returns.

---

## Q8. Satellite: Sentinel/Landsat/VIIRS for Indian industrial sites

### Takeaway
Methods are proven elsewhere (Banque de France NO2 nowcasting of industrial production; infrared cement-plant index across >500 plants; ECB NO2 oil-demand nowcast covering India). India-specific Sentinel-5P work shows plant-level detectability: power plants making up 99% of India's coal generation are detected via SO2. I found no India stock-level satellite study.

### Cited Findings
- Daily NO2 data significantly improves nowcasts of monthly industrial production vs benchmarks. — [Banque de France, "Can satellite data on air pollution predict industrial production?"](https://www.banque-france.fr/index.php/en/publications-and-statistics/publications/can-satellite-data-air-pollution-predict-industrial-production)
- An infrared-based satellite index of activity at >500 cement plants outperforms benchmarks. — [Banque de France WP (2023)](https://www.banque-france.fr/system/files/2023-06/wp916.pdf) **[UNVERIFIED which BdF WP number; search snippet]**
- NO2 used for monthly oil-consumption forecasting across 10 economies including India. — [ECB WP 3198](https://www.ecb.europa.eu/pub/pdf/scpwps/ecb.wp3198~e3858c52a3.en.pdf)
- Sentinel-5P SO2 detection covered power plants accounting for 99% of India's coal-based generation, and flagged cement, copper, steel and aluminium sources. — [ISPRS Annals 2026](https://isprs-annals.copernicus.org/articles/XI-4-2026/393/2026/isprs-annals-XI-4-2026-393-2026.pdf)
- 2003–2012 satellite NO2 strongly correlated with economic growth; individual steel smelters and cement identified as regional sources. — [Hilboll et al., ACP preprint acp-2017-101](https://acp.copernicus.org/preprints/acp-2017-101/acp-2017-101.pdf)

### Inferences
- Free Sentinel-2 (optical, ~5-day revisit) and Sentinel-5P (daily NO2/SO2) make it feasible to monitor specific large Indian sites: Jamnagar, Mundra, JSW Vijayanagar, Tata Kalinganagar, UltraTech clusters, NTPC stations. Monsoon cloud cover (Jun–Sep) degrades optical and partly TROPOMI coverage. SAR (Sentinel-1) is cloud-independent.
- Low commoditisation for small/mid-cap Indian industrials; large caps are likely covered by global satellite vendors.

### Gaps
- No study of satellite signals vs Indian company results or stock returns was found.
- No information was collected on Indian investors or brokers using satellite data.

---

## Q9. Lead-time evidence in India (cross-cutting)

### Takeaway
I found no peer-reviewed India study showing that any of these trails predicts corporate announcements or stock moves. The evidence is anecdotal or practitioner-level: Vahan before monthly sales, homologation and BIS before launches, DAC AoN before defence orders (with a long, uncertain lag), and Kpler AIS for crude flows (with false positives). Every India lead-time estimate must come from your own backtests.

### Cited Findings
- The Oxford study (US/EU, n=7) found a last visit ~61 days before announcement, with the strongest window 1–2 months before. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92)
- Occidental–Berkshire: ~2-day lead. — [Bloomberg](https://www.bloomberg.com/news/articles/2019-04-29/occidental-jet-flew-to-omaha-over-the-weekend-flight-data-shows)
- India alt-data adoption is said to lag the US. A 2021 Neudata India primer exists but details are paywalled. IMARC sizes the India alternative-data market at USD 392.8m in 2025. — [Neudata 2 Jun 2021](https://www.neudata.co/intelligence/back-to-basics-india-and-alternative-data); [IMARC](https://www.imarcgroup.com/india-alternative-data-market) **[market-size estimate from commercial research firm]**
- AoN → revenue up to 3–5 years. — [Angel One](https://www.angelone.in/news/stocks/dac-clears-79-000-crore-defence-orders-when-will-hal-bel-and-mazagon-dock-see-revenue)
- Kpler destination signals preceded, and in Jan 2026 contradicted, Reliance's own statements. — [Business Standard](https://www.business-standard.com/companies/news/reliance-denies-russian-crude-shipments-jamnagar-refinery-126010600124_1.html)

### Inferences
- Approximate lead-time ranking (to verify by backtest):
  1. Months to years: EC/ToR filings, state CTE applications, DAC AoN, DGCA registrations of new jets (promoter wealth/expansion), trademark filings.
  2. Weeks to months: ARAI homologation, BIS/BEE/WPC, CDSCO SEC recommendations, jet visits (M&A/JV).
  3. Days to weeks: Vahan intra-month, CEA coal stocks, Grid-India, AIS port calls, app ranks.
  4. Hours to days: procurement awards vs LODR disclosure, USFDA 483 vs company disclosure.

### Gaps
- No India-specific event study was found for any trail. This is the biggest gap.

---

## Q10. Access: machine-readable vs scrape vs login/CAPTCHA

### Takeaway
Free and fetchable by URL pattern (best for a compliant pipeline): Grid-India PSP, CEA PSP, CEA daily coal stock, Shipmin monthly cargo, Parivesh certificate PDFs, EAC minutes (legacy), CDSCO SEC PDFs, IPO Journal, Naukri JobSpeak. Scrape-only, no login (verify ToS): Vahan dashboard (possible geo-restriction), legacy EC search pages. CAPTCHA-gated (do not automate): IP India TM public search, GeM bid search and results, CPPP award notices (and reportedly the CPPP tender list since Oct 2026), GePNIC state portals. Licence-restricted: GFW (non-commercial), AISHub (contribute-to-access), Kpler/Sensor Tower/JetTrack (paid).

### Cited Findings
- See the per-trail citations above: [Grid-India PSP](https://report.grid-india.in/ReportData/Daily%20Report/PSP%20Report/2023-2024/June%202023/07.06.23_NLDC_PSP.pdf); [CEA coal](https://npp.gov.in/public-reports/cea/daily/fuel/02-09-2026/dailyCoal1-2026-09-02.pdf); [Shipmin](https://www.shipmin.gov.in/sites/default/files/Cargo%20handled%20at%20Major%20Ports%20July%202026.pdf); [Parivesh certificates](https://parivesh.nic.in/certificates/Prakash_Industries_Limited/2/5698300/IA_CG_IND1_431300_2023_5698301_-signed.pdf); [CDSCO SEC](https://cdsco.gov.in/opencms/opencms/en/Committees/SEC/); [TMR CAPTCHA](https://tmrsearch.ipindia.gov.in/tmrpublicsearch/); [GeM/CPPP CAPTCHA per Apify](https://apify.com/automation-lab/gem-global-tender-scraper); [GFW licence](https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/license-rate-limits); [AISHub](https://aishub.net/join-us); [Vahan geo-restriction note](https://ev-bus-tracker.pages.dev/registrations/)
- History depth:
  - Grid-India daily PSP: confirmed for at least FY2022-23 onwards in the results.
  - CEA daily coal: Jan 2025–Sep 2026 seen in results.
  - Vahan: scraper example from Dec 2009. — [GitHub](https://github.com/abhishekkumarai/vahan_parivahan_scrape)
  - Naukri JobSpeak: base July 2008.
  - Parivesh 2.0 tracking: proposals from 5 Sep 2022.
  - JetTrack (US): 10+ years.

### Inferences
- PDF-heavy sources (CEA coal, Grid-India, EC certificates) need robust table extraction. The CEA coal PDFs reportedly extract with jumbled columns.

### Gaps
- Earliest available dates for Grid-India PSP, CEA coal stock and Parivesh legacy data were not confirmed.
- Terms of use and robots.txt for each government portal were not checked.

---

## Q11. Uniqueness vs commoditisation

### Takeaway
Most commoditised: Vahan (broker monthly notes, daily media coverage), DAC AoN approvals (retail media), USFDA 483s (disclosed by companies), BIS phone listings (tech media), app downloads (Sensor Tower in broker notes), and Kpler crude flows (Bloomberg/Reuters). Least used (no evidence of investor use found): Parivesh EC/ToR filings and capacity fields, state PCB CTE/CTO, CDSCO SEC PDFs, DGCA jet registration/de-registration and India-specific ADS-B tracking, CEA plant-level coal stock as a company-level signal, and satellite data for mid-cap Indian industrial sites.

### Cited Findings
- Vahan usage by brokers: [ICICI Direct](https://www.icicidirect.com/mailcontent/idirect_monthly_autovolumes_feb26.pdf); [PL Capital](https://plindia.com/ResReport/Automobiles-2-1-26-PL.pdf); [Autocar Pro/Nomura](https://www.autocarpro.in/analysis/september-auto-sales-seen-strong-as-festive-demand-low-base-lift-volumes-134977?amp=1)
- DAC coverage by retail media and brokers: [Business Standard/Motilal Oswal](https://www.business-standard.com/markets/news/3-3-trillion-defence-approvals-lift-visibility-motilal-oswal-backs-psus-bel-bdl-hal-defence-sector-stocks-dac-125123000209_1.html); [Upstox](https://upstox.com/news/market-news/stocks/bharat-electronics-hal-beml-defence-stocks-in-spotlight-as-centre-clears-2-12-lakh-crore-procurement-proposals/article-202419/)
- App data in broker notes: [Inc42/Bernstein](https://inc42.com/?p=439669)
- Kpler in mainstream press: [Bloomberg](https://www.bloomberg.com/news/articles/2026-01-02/tankers-laden-with-russian-oil-sail-toward-reliance-refinery)
- Homologation and BIS mined by media: [Rushlane](https://www.rushlane.com/mahindra-be-6-and-xev-9e-new-variants-homologated-details-12526747.html); [Smartprix](https://www.smartprix.com/bytes/xiaomi-18t-clears-bis-certification-hinting-at-an-india-launch/)

### Inferences
- "Least used" means absence of evidence in this search, not proof of non-use. Large foreign funds may run proprietary versions.

### Gaps
- No survey of Indian buy-side alt-data usage by dataset was found.

---

## Q12. Privacy and legal concerns (individuals vs companies)

### Takeaway
Company-level physical trails (clearances, certifications, registrations, port and power data) carry low privacy risk. Executive-movement tracking touches personal data: DPDP Act s.3(c)(ii) exempts data "made publicly available" by the data principal, but its scope for scraping and aggregation is unsettled, and MeitY has said scraping remains subject to the IT Act. Under SEBI PIT, trading on information that is "generally available" (accessible on a non-discriminatory basis) is not insider trading. Whether proprietary analysis derived from public data could be UPSI remains formally open. Bypassing CAPTCHAs or access controls risks IT Act unauthorised-access exposure and is excluded here.

### Cited Findings
- DPDP Act 2023 s.3(c)(ii) excludes personal data that the data principal, or someone legally obliged, made publicly available. In August 2024 the MoS MeitY told the Rajya Sabha that scraping publicly available user data remains subject to the IT Act. Commentators say the exemption requires verifying the source and does not clearly survive aggregation or profiling. — [IAPP](https://iapp.org/news/a/scraping-public-data-in-india-innovation-enabler-or-privacy-threat-); [Law.asia on DPDPA exemption](https://law.asia/publicly-available-data-dpdpa/); [India Briefing](https://www.india-briefing.com/news/india-dpdp-act-publicly-available-personal-data-46899.html/); [Law School Policy Review, Jan 2026](https://lawschoolpolicyreview.com/2026/01/13/publicly-available-data-under-the-dpdp-act-the-limits-of-exemptions-in-ai-driven-processing/)
- Scraping may fall outside DPDP yet breach contract (ToS), IP, or unauthorised-access provisions under other laws. — [Law.asia on scraping legality](https://law.asia/india-data-scraping-regulation/)
- SEBI PIT: "generally available information" means information accessible to the public on a non-discriminatory basis. SAT (FCRPL v SEBI, 2024) held SEBI's WTM erred in reading it narrowly as only exchange-disseminated information. — [Cyril Amarchand Mangaldas dispute blog, Feb 2024](https://disputeresolution.cyrilamarchandblogs.com/2024/02/sats-verdict-in-fcrpl-others-v-sebi-setting-the-dust-on-interpretation-of-generally-available-information-in-insider-trading-cases/)
- Open question: whether research available on a discriminatory basis but built entirely from generally available information is UPSI "still remains unanswered." — [ICSI, Critical issues in SEBI PIT Regulations](https://icsi.edu/media/filer_public/0c/db/0cdb7f05-03f9-4969-85ce-fa91234c6bed/critical_issues_in_sebi_pit_regulations-cs_manoj_banthia.pdf)
- A 2024 amendment reportedly clarified that unverified media reports are not "generally available information." — per search summary, source among [Mondaq](https://www.mondaq.com/india/directors-and-officers/1573456/insider-trading-regulations-sebi-tightens-the-noose) / [LiveLaw](https://livelaw.in/law-firms/articles/conundrum-unpublished-information-insider-trading-regulations-171131) **[UNVERIFIED: exact provision not confirmed]**
- The Oxford authors argue business aircraft have a right to privacy; 56% of business jets are on commercial-tracker block lists, but ADS-B Exchange does not filter. — [Paper PDF](https://ora.ox.ac.uk/objects/uuid:3df6e2a7-f82a-4119-9326-6c658c559b8e/files/m5de7777882818ef04ebc649b064e1d92); [ADS-B Exchange FAQ](https://www.adsbexchange.com/?p=18862)

### Inferences
- Lower risk: aggregating company-attributed public filings (EC, CTE, SEC, homologation leaks published by media, DGCA corporate registrations, Grid-India/CEA data).
- Higher risk: building movement profiles of named promoters or executives from ADS-B. Promoter jets in India are often promoter-family use, which raises personal-data and reputational issues, and a private algorithm should store only aircraft-level, corporate-attributed events.
- Information obtained from insiders, such as airport staff, port staff or government officials leaking unpublished approvals, is a different category. It could constitute UPSI misuse and must be excluded.

### Gaps
- No SEBI order or consultation specifically addressing alternative or scraped data was found.
- The text of the 2024 PIT amendment and any 2025–26 changes were not verified.
- DPDP Rules (2025) specifics on scraping were not reviewed.
