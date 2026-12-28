# 每週天氣展望

每週日晚上把下週展望寫進 `outlook/latest.md` 並推到 main，部署會自動把它加到每個浪點日曆，成為一個橫跨週一到週日的全天事件「Week N 天氣展望」（N 為 week_start 的 ISO 週次）。

格式（UTF-8）：

```markdown
---
week_start: 2026-12-28
---
這裡寫展望內文，純文字或簡單 Markdown，會原樣放進事件說明。
```

- `week_start`：該週週一的日期（YYYY-MM-DD），事件從這天到週日。
- 檔案不存在就不產生展望事件；front matter 格式錯誤會在建置 log 顯示警告並略過，不影響每日預報。
- 每週直接覆寫同一個檔案即可；舊週的事件會從日曆消失。
