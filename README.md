# surf-calendar

可訂閱的台灣衝浪日曆：各浪點早午適合度與多家預報模式。

👉 訂閱頁面：https://byc781.github.io/surf-calendar/

## 內容

- 每個浪點一個 `.ics`，每天一個全天事件，例如 `🌊 早 ★★★☆☆｜午 ★★☆☆☆ 中角`。
- 早 06–10、午 14–17 兩個時段各 1–5 星，依浪高、週期、浪向、風（離岸 / 側風 / 向岸與風速）與潮汐，以多模式共識（中位數）用固定規則計算。
- 事件說明列出每個模式的浪高 / 週期 / 浪向、風速 / 陣風 / 風向，以及共識值、潮汐與產生時間。
- 每週展望：見 [`outlook/README.md`](outlook/README.md)。

浪點：金山中角、福隆、宜蘭雙獅（頭城）、外澳、烏石港、大溪蜜月灣。

## 資料來源

- 海浪：Open-Meteo Marine API（ECMWF WAM、Météo-France、DWD GWAM、NOAA GFS-Wave）
- 風：Open-Meteo Forecast API（ECMWF IFS、GFS、ICON、JMA、GEM、UKMO、Météo-France、CMA）
- 潮汐：中央氣象署開放資料「潮汐預報-未來 1 個月潮汐預報」（F-A0021-001），需要 API 金鑰；沒有金鑰時略過潮汐，評分不看潮汐。

## 調整浪點與門檻

所有門檻都在 [`spots.toml`](spots.toml)：浪向範圍、離岸風向範圍、好浪高度、最小週期、偏好潮位、潮汐預報站。評分規則在 [`surfcal/score.py`](surfcal/score.py) 的 `stars()`。

## 本機執行

```sh
uv run pytest -q                       # 測試
uv run python -m surfcal.build public  # 產生 public/*.ics 與 index.html
```

## 部署

GitHub Actions（`.github/workflows/build.yml`）每天台灣時間約 04:30 與 16:30、以及每次推到 main 時建置並部署到 GitHub Pages。

### 設定中央氣象署金鑰

1. 到 https://opendata.cwa.gov.tw/ 註冊會員，在「會員資訊 → API 授權碼」取得授權碼。
2. 在 repo 的 Settings → Secrets and variables → Actions → New repository secret，名稱 `CWA_API_KEY`，值貼上授權碼。
   或用指令：`gh secret set CWA_API_KEY -R BYC781/surf-calendar`
3. 到 Actions 手動執行一次「產生並部署衝浪日曆」（或等下次排程）。
