# Cycling Athlete Lab｜自行車個人專項數據分析

**v0.3 · 教練評估原型**。不是公路訓練軟體的複製品，而是將場地短距離、場地中長距離、公路的需求分開，讓教練用單一選手、可追溯的數據檢視能力輪廓與變化。參考 WKO5 與 Intervals.icu 的圖表理念；未重製專有模型。

## 快速開啟（Windows）

1. 安裝 Python 3.11 或 3.12（若尚未安裝）。
2. GitHub 頁面選 Code → Download ZIP，解壓縮。
3. 雙擊 `start-windows.bat`。第一次會安裝套件並開啟本機瀏覽器。
4. 或自行於專案目錄執行：

```sh
python -m pip install -r requirements.txt
python -m athlete_lab.app --open
```

本機網址：**http://127.0.0.1:8765**。先選專項，再按「查看合成展示」即可檢視圖表。關閉終端機即停止工作站。尚未部署公網；程式碼公開，原始檔案與分析結果不公開。

## 三類專項

| 分析模組 | 關鍵指標 |
|---|---|
| 場地短距離 | 1、5、10、15、30、60 秒 MMP；功率／迴轉；飛行200m、站立起跑測驗 |
| 場地中長距離 | 30–60秒、2–5分鐘、CP、W′；3/4km個追及專項測驗、MAP |
| 公路 | 5–60分鐘與2小時功率、W/kg、耗能後功率、負荷與恢復、ITT測驗 |

目前可用：FIT 多檔匯入、日期篩選、功率持續曲線、W/kg、歷次峰值趨勢、功率－迴轉、疲勞後功率、平台摘要與模型／HRV／RHR、教練確認測驗、個人能力比值、參考資料來源卡片、下載本機分析 JSON。無數值標示空缺，不補零。

## Intervals.icu 匯入

資料入口設計相容於既有 `intervals-icu-report` 已授權的單一選手原始資料快照。先取得個別選手私有快照／roster，再於本機轉換：

```sh
python -m athlete_lab.intervals_export --raw-dir /path/to/raw --athlete-id i123 --roster /path/to/weekly_roster.json --expected-as-of YYYY-MM-DD --output /private/export.json
```

資料仍需明確選定選手、核對授權快照日期及完整雜湊；CLI 不持有 API 金鑰、不修改來源、不自動同步，也不將摘要偽裝成逐秒資料。輸出 JSON 選取到工作站即可。FIT 建議使用同一選手代碼，需勾選確認。詳見 [架構與指標限制](docs/architecture.md)。

## 生理與天賦指標的判讀

- 觀測 MMP 不等於最佳能力或實測 FTP。5分鐘功率不自動當 MAP。
- CP/W′ 只在至少三次獨立、經教練確認的不同時長最大努力可配適時估算。
- Pmax / FTP / MAP / VO₂max / 乳酸等有明確來源或測驗才列出。平台模型值單列。
- 能力比值不作自動天賦分級；青少年成熟度、訓練年齡、賽事環境、測驗品質、技術與教練判讀須另外考量。
- [國際參考資料登錄](reference/sources.json) 區分官方賽事、具名公開案例、群體研究和匿名開放資料。未確認權利與可比較性不擷取、不製造職業選手 FIT，成人職業群體不作青少年門檻。

## 驗證及下一版

```sh
python -m unittest discover -s tests -p "test_analysis.py"
python -m unittest discover -s tests -p "test_intervals_export.py"
```

持續整合僅使用合成資料。下一版：真實選手快照及 FIT 以教練授權驗收、專項測驗分段與重複衝刺、長期趨勢與比較、明確來源與授權的參考數據、私有儲存及教練＆選手登入。此版本不會修改既有週報或 Intervals.icu 資料。

**禁止把真實選手姓名、ID、FIT、健康資料、金鑰、匯出分析或快照加入公開 Git 儲存庫。** `.gitignore` 只是防呆，不等同保密機制。

## v0.2 生理指標與趨勢

- 平台每週精確時窗 W / W/kg，模型 CP、FTP、W′（kJ）、Pmax 分別呈現及圖表；疲勞曲線來源門檻未知，絕不混作 10/20/30 kJ/kg。
- 教練確認的 FTP、MAP、VO₂max 與平台估值分列；沒有最大努力與測驗證據即 unavailable。
- W′總耗用 = 每秒 max(P−CP,0) 的和，並非淨缺額。只有近60日模型、個別測得 τ、恢復功率及容差（≤30 W）、校準日期與證據，以及完整符合條件的功率紀錄，才呈現假設初始全滿的 W′bal 指數恢復模型。
- Durability 同一騎乘同時窗比較完整 <10 kJ/kg 窗與累積前置功 ≥10/20/30 kJ/kg 的最佳觀測與留存率；須有日期體重和完整秒級能量；非控制實驗。
- 科學依據：[CP](https://pmc.ncbi.nlm.nih.gov/articles/PMC5070974/)、[團追 W′ 恢復](https://pubmed.ncbi.nlm.nih.gov/36068071/)、[個人化恢復](https://pubmed.ncbi.nlm.nih.gov/37470470/)、[公路 Durability](https://pubmed.ncbi.nlm.nih.gov/34586952/)。

平台功率曲線中的 `vo2max_5m` 和 `mapPlot.map` 若存在，保留原始欄位來源並以獨立平台參考值顯示（mapPlot 的平台方法未核實）；wellness VO₂max 可能缺漏，不混用、不填補，不能取代教練實測。缺值的舊匯出須重新執行本機匯出。

同模型、同曲線型態、等長且相鄰週的有效估值：CP/FTP 絕對相對變化 >15%，W′ >30% 標示為工程審查提醒，不是生理閾值或自動判斷能力升降；資料缺漏、間隔不連續或數值無效不跨期比較。

## v0.3 比較生理輪廓

正確分列 `mapPlot.mapWatts` W、`mapPlot.map` W/kg、`mapPlot.mapSecs` s、`poR2`（若提供）；舊匯出 `map_plot_w` 只保留單位未核實參考值。`vo2max_5m` 是五分鐘衍生估計，非直接實測。FFT、Morton 同期間比較 CP/W′ 變動 >15%/30% 只作工程審查，ECP 並非獨立驗證。現行 Ride FTP/快照體重不作歷史測量；CP/kg與W′ J/kg明確使用快照體重。全期、90日、42日、週期與選定FIT分開，不生成缺失資料。

私有歷史輸入可選：在原匯出命令加 `--history-export /private/history.json`。JSON 形式（合成示例）：

```json
{"schema_version":1,"athlete_id":"i123","history":[{"period":"all","snapshot_at":"2026-01-01","period_start":null,"period_end":"2026-01-01","source_status":"available","payload":{"list":[{"secs":[300],"watts":[250],"watts_per_kg":[4.0],"mapPlot":{"mapWatts":320,"map":5.1,"mapSecs":240,"poR2":0.9}}]}}]}
```

`period` 為 all / 90d / 42d / weekly；90d/42d 是平台名義視窗，保留實際起迄或 null；含首尾天數與名義值不同會明示，不改日期，歷史資料在獨立來源期間中呈現，不覆蓋週期日期篩選。檔案只限本機私有，單人 ID 必須一致，不需要 API key。

歷史匯出保留 offset-aware RFC3339 `snapshot_at`（也接受明示日期）；Taipei 日期僅用於截止判定。同日不同擷取時間不混用，畫面各名義期間顯示最新快照，完整觀測仍留在私有分析 JSON 用於工程審查；較早已知全期峰值下修或可比較近期峰值超過全期 1 W / 0.02 W/kg 均提示可能來源差異，不判定生理變化。

若指定 `--expected-as-of`，歷史擷取日不得晚於該日期；歷史 MAP 容許缺漏，來源曲線體重與 W／W/kg 不一致 >0.02 W/kg 時不顯示 CP/MAP 比例；CP≥MAP 提醒工程審查。
