# Golden set review sheet (T2.6)

All 40 rows are `status=draft`. To approve a row, change `"status": "draft"` to `"approved"` in `eval/golden/v1.jsonl`. Only approved rows count. Each quote below is checked to match the filing text at its offsets.

## q01 [dev] cross_year
**Q:** How did BOGS brand sales trend in fiscal 2024 versus fiscal 2025?
*Note:* BOGS
- `0001558370-25-002984` 44597-44657: > BOGS sales declined 27% in 2024, compared to the prior year.
- `0001104659-26-027690` 47892-47962: > The BOGS business remains difficult, with sales down 11% for the year.

## q02 [test] cross_year
**Q:** How did consolidated net sales change between fiscal 2024 and fiscal 2025?
*Note:* net sales
- `0001104659-26-027690` 49812-49908: > Consolidated net sales for 2025 were $276.2 million, down 5% compared to $290.3 million in 2024.
- `0001558370-25-002984` 47872-47968: > Consolidated net sales for 2024 were $290.3 million, down 9% compared to $318.0 million in 2023.

## q03 [test] cross_year
**Q:** How did the number of record holders of Weyco stock change from the fiscal 2024 filing to the fiscal 2025 filing?
*Note:* holders
- `0001558370-25-002984` 39817-39889: > There were 80 holders of record of our common stock as of March 1, 2025.
- `0001104659-26-027690` 39722-39794: > There were 74 holders of record of our common stock as of March 1, 2026.

## q04 [test] cross_year
**Q:** How did total worldwide headcount differ between the end of fiscal 2024 and the end of fiscal 2025?
*Note:* employees
- `0001558370-25-002984` 4218-4315: > As of December 31, 2024, we employed 580 persons worldwide, of whom 413 were full-time employees.
- `0001104659-26-027690` 4246-4343: > As of December 31, 2025, we employed 569 persons worldwide, of whom 408 were full-time employees.

## q05 [dev] cross_year
**Q:** What was the sales trend for the Forsake brand in fiscal 2024, and what did Weyco decide about it in fiscal 2025?
*Note:* Forsake
- `0001558370-25-002984` 50073-50108: > | Forsake | 1,018 | 1,318 | (23)% |
- `0001104659-26-027690` 48542-48617: > we made the strategic decision to wind down operations of the Forsake brand

## q06 [test] lookup
**Q:** How many regular employees did ExxonMobil have at the end of 2025?
*Note:* Headcount fact in Item 1.
- `0000034088-26-000045` 4343-4471: > The number of regular employees was 58 thousand, 61 thousand, and 62 thousand at years ended 2025, 2024, and 2023, respectively.

## q07 [test] lookup
**Q:** What output goal does ExxonMobil have for its West Texas and New Mexico shale acreage by 2030?
*Note:* Permian target in MD&A.
- `0000034088-26-000045` 131464-131562: > ExxonMobil expects to increase production in the Permian Basin to approximately 2.5 Moebd by 2030.

## q08 [test] lookup
**Q:** What value of ExxonMobil shares and how much debt were involved in the May 2024 Pioneer takeover?
*Note:* Acquisition consideration.
- `0000034088-26-000045` 194798-194961: > we issued 545 million shares of ExxonMobil common stock having a fair value of $63 billion on the acquisition date and assumed debt with a fair value of $5 billion

## q09 [dev] lookup
**Q:** On what date did Johnson & Johnson complete the purchase of the company that makes CAPLYTA?
*Note:* acquisition date
- `0000200406-26-000016` 99434-99522: > acquired with the Intra-Cellular Therapies (Intra-Cellular) acquisition on April 2, 2025

## q10 [test] lookup
**Q:** What portion of Johnson & Johnson's fiscal 2025 total revenues came from its largest product, DARZALEX and DARZALEX FASPRO combined?
*Note:* top product share
- `0000200406-26-000016` 12058-12139: > accounted for approximately 15.0% of the Company's total revenues for fiscal 2025

## q11 [test] lookup
**Q:** What was Johnson & Johnson's employee voluntary turnover rate in 2025?
*Note:* turnover
- `0000200406-26-000016` 29469-29525: > In 2025, the Company's voluntary turnover rate was 5.8%.

## q12 [test] lookup
**Q:** By how much did Apple raise its quarterly cash dividend per share in 2026?
*Note:* dividend change
- `0000320193-26-000026` 131979-132060: > raised its quarterly dividend from $0.26 to $0.27 per share beginning in May 2026

## q13 [dev] lookup
**Q:** How many full-time equivalent employees did Apple have at the end of fiscal 2026?
*Note:* headcount lookup
- `0000320193-26-000026` 17891-17986: > As of September 26, 2026, the Company had approximately 167,000 full-time equivalent employees.

## q14 [test] lookup
**Q:** How many people did Weyco employ worldwide at the end of fiscal 2025, and how many of them worked full time?
*Note:* Item 1 headcount
- `0001104659-26-027690` 4246-4343: > As of December 31, 2025, we employed 569 persons worldwide, of whom 408 were full-time employees.

## q15 [test] lookup
**Q:** What effective income tax rate did Weyco report for fiscal 2025?
*Note:* Item 7 tax rate
- `0001104659-26-027690` 52608-52697: > Our effective tax rates for 2025 and 2024 were 28.0% and 23.9%, respectively. See Note 13

## q16 [test] lookup
**Q:** How many holders of record did Weyco's common stock have as of March 2025, per the fiscal 2024 annual report?
*Note:* Item 5
- `0001558370-25-002984` 39817-39889: > There were 80 holders of record of our common stock as of March 1, 2025.

## q17 [dev] lookup
**Q:** What were Florsheim Australia's net sales in fiscal 2024 and what did they decline from the year before?
*Note:* Item 7 Other
- `0001558370-25-002984` 53982-54082: > Net sales at Florsheim Australia totaled $23.6 million in 2024, down 20% from $29.6 million in 2023.

## q18 [test] lookup
**Q:** How many branches did JPMorgan Chase own or lease at the end of 2025?
*Note:* Properties item.
- `0001628280-26-008131` 153958-154029: > the Firm owned or leased 5,083 branches in 48 states and Washington D.C

## q19 [test] lookup
**Q:** What is the total number of staff JPMorgan Chase had worldwide at year-end 2025, and in how many countries?
*Note:* Item 1 human capital.
- `0001628280-26-008131` 33586-33671: > had 318,512 employees globally. JPMorganChase’s employees are located in 66 countries

## q20 [test] multi_section
**Q:** What share of ExxonMobil's proved reserves were undeveloped at year-end 2025, and how much did upstream capital spending reach that year?
*Note:* Needs reserves disclosure and MD&A capex.
- `0000034088-26-000045` 55323-55521: > approximately 7.0 billion oil-equivalent barrels (GOEB) of ExxonMobil’s proved reserves were classified as proved undeveloped. This represents 36 percent of the 19.3 GOEB reported in proved reserves
- `0000034088-26-000045` 166134-166206: > Upstream spending of $24.7 billion in 2025 was up $4.4 billion from 2024

## q21 [dev] multi_section
**Q:** What share of Johnson & Johnson's fiscal 2025 revenue did STELARA represent, and roughly how much of its sales were in the United States?
*Note:* Item 1 share plus Item 7 US dollars
- `0000200406-26-000016` 12803-12906: > STELARA (ustekinumab) accounted for approximately 6.5% of the Company's total revenues for fiscal 2025.
- `0000200406-26-000016` 98732-98817: > Sales of STELARA in the United States were approximately $3.8 billion in fiscal 2025.

## q22 [test] multi_section
**Q:** How much stock did Apple buy back in fiscal 2026, and how much new repurchase authorization did it announce in April 2026?
*Note:* Item 5 authorization plus Item 7 actual repurchases
- `0000320193-26-000026` 116780-116875: > On April 30, 2026, the Company announced an additional program to repurchase up to $100 billion
- `0000320193-26-000026` 132062-132132: > During 2026, the Company repurchased $85.8 billion of its common stock

## q23 [test] multi_section
**Q:** Which countries does Apple name as targets of new U.S. import tariffs in its risk disclosures, and how does it account for any tariff refunds it receives?
*Note:* Item 1A countries plus Item 7 accounting
- `0000320193-26-000026` 26623-26841: > Beginning in the second quarter of 2025, new tariffs were announced on imports to the U.S., including additional tariffs on imports from China mainland, India, Japan, South Korea, Taiwan, Vietnam and the European Union
- `0000320193-26-000026` 121946-122022: > has recognized any refunds received as a reduction of products cost of sales

## q24 [test] multi_section
**Q:** For fiscal 2025, what share of total net sales came from the Retail segment, and how did that segment's sales change over the year?
*Note:* Item 1 + Item 7
- `0001104659-26-027690` 3520-3605: > Sales in our Retail segment constituted 13% of total net sales in both 2025 and 2024.
- `0001104659-26-027690` 48934-48991: > Net sales in our retail segment declined 8% for the year.

## q25 [dev] multi_section
**Q:** In fiscal 2025, how large was the special dividend per share declared in the fourth quarter, and how much did Weyco actually pay out in cash dividends during the year?
*Note:* Item 5 + Item 7
- `0001104659-26-027690` 40934-41079: > we declared our regular quarterly dividend of $0.27 per share as well as a special cash dividend of $2.00 per share, for a total of $21.6 million
- `0001104659-26-027690` 60337-60464: > Cash dividends paid in 2025 totaled $7.7 million and included three dividend payments that were both declared and paid in 2025.

## q26 [test] multi_section
**Q:** As of the fiscal 2024 report, what additional tariff applied to Chinese imports, and what steps was Weyco taking in response?
*Note:* Item 1A + Item 7
- `0001558370-25-002984` 9311-9362: > an additional 20% tariff on all imports from China.
- `0001558370-25-002984` 44074-44163: > we have already begun negotiating price reductions with a number of our Chinese suppliers

## q27 [test] multi_section
**Q:** On what date in 2026 must JPMorgan Chase file its annual capital plan submission, and what return on common equity did it earn for 2025?
*Note:* Item 1 regulation plus MD&A metric.
- `0001628280-26-008131` 10744-10816: > The Firm is required to file its annual CCAR submission on April 6, 2026
- `0001628280-26-008131` 169251-169290: > | Return on common equity | 17% | 18% |

## q28 [test] multi_section
**Q:** What was JPMorgan Chase's Standardized CET1 ratio at the end of 2025, and what stress-test outcome could raise its capital buffer requirement?
*Note:* Risk factor plus MD&A metric.
- `0001628280-26-008131` 169482-169514: > | CET1 capital | 14.6% | 15.7% |
- `0001628280-26-008131` 95597-95724: > increases in estimated stress losses as determined by the Federal Reserve under CCAR, which could increase JPMorganChase’s SCB.

## q29 [dev] table
**Q:** What was ExxonMobil's non-GAAP cash flow from operations and asset sales for 2025, in millions?
*Note:* Non-GAAP reconciliation row.
- `0000034088-26-000045` 420199-420282: > | Cash flow from operations and asset sales (Non-GAAP) | 55,128 | 60,009 | 59,447 |

## q30 [test] table
**Q:** What were ExxonMobil's total revenues and other income for 2025, in millions of dollars?
*Note:* Income statement row.
- `0000034088-26-000045` 224228-224293: > | Total revenues and other income | 332,238 | 349,585 | 344,582 |

## q31 [test] table
**Q:** How much did Johnson & Johnson spend on research and development in fiscal 2025, in millions of dollars?
*Note:* R&D row from income statement
- `0000200406-26-000016` 158089-158152: > | Research and development expense | 14,665 | 17,232 | 15,085 |

## q32 [test] table
**Q:** How much did Apple spend on research and development in fiscal 2026, in millions of dollars?
*Note:* R&D from MD&A table
- `0000320193-26-000026` 127673-127717: > | Research and development | $45,765 | 32% |

## q33 [dev] table
**Q:** What was Apple's total gross margin percentage in fiscal 2026?
*Note:* gross margin pct row
- `0000320193-26-000026` 126625-126682: > | Total gross margin percentage | 48.8% | 46.9% | 46.2% |

## q34 [test] table
**Q:** In the fiscal 2025 segment analysis, what were net sales for the North American Wholesale segment in 2025 and 2024?
*Note:* segment table
- `0001104659-26-027690` 53258-53315: > | North American Wholesale | $216,754 | $227,940 | (5)% |

## q35 [test] table
**Q:** What were total North American Wholesale segment net sales in fiscal 2024 compared with 2023?
*Note:* segment table FY24
- `0001558370-25-002984` 50211-50282: > | Total North American Wholesale Segment | $227,940 | $250,400 | (9)% |

## q36 [test] table
**Q:** What was JPMorgan Chase's book value per share at the end of 2025?
*Note:* Selected financial data row.
- `0001628280-26-008131` 158930-158981: > | Book value per share | 126.99 | 116.07 | 104.45 |

## q37 [dev] unanswerable
**Q:** What was JPMorgan Chase's customer Net Promoter Score in 2025?
*Note:* No Net Promoter or customer satisfaction metric appears in the filing.
- (no gold: must answer `not_disclosed`)

## q38 [test] unanswerable
**Q:** What was the total 2025 pay package of ExxonMobil's chief executive?
*Note:* Executive pay is only incorporated by reference to the proxy; no figure in the filing.
- (no gold: must answer `not_disclosed`)

## q39 [test] unanswerable
**Q:** What were Weyco's Scope 1 and Scope 2 greenhouse gas emissions in fiscal 2025?
*Note:* no emissions data in either filing
- (no gold: must answer `not_disclosed`)

## q40 [test] unanswerable
**Q:** Which wholesaler accounted for the 21.8% share of Johnson & Johnson's gross revenues in fiscal 2025?
*Note:* Filing gives wholesaler percentages (21.8, 15.5, 11.1) but never names the wholesalers; checked Cencora, AmerisourceBergen, McKesson, Cardinal, largest customer
- (no gold: must answer `not_disclosed`)
