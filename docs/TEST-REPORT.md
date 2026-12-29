# IVR 測試報告

以下為 2026-12-29 的本機 IVR 驗收。公開版的自動化 RTP 測試會在測試期間建立短技術訊號，GitHub Pages 的示範錄音獨立放在 docs/demo-audio。最初於同日在本機 Windows Docker Desktop 的 Linux 容器執行。容器使用 Ubuntu 24.04、Asterisk 22.12.0 與 PJSIP。自動化話機送出真正的 UDP SIP INVITE、REGISTER、ACK、BYE、REFER、RTP 與 RFC4733 事件。服務時段測試使用各自隔離的容器、合成日期與臺北時區。測試國定假日及補班時用測試排程，不拿日期當機關核定日曆。

| 項目 | 結果 | 已驗證內容 |
| --- | --- | --- |
| 1. 撥入 7000 | 通過 | 9001 驗證註冊，經 Windows 主機發布埠撥 7000，接聽、收到非靜音 RTP、掛斷。 |
| 2. M0 主選單 | 通過 | 1、2、3、9、0 到達指定節點，0 播報範圍後返回。重聽不再次進入開場節點。 |
| 3. P1–P4 | 通過 | 四項 FAQ 各自可進入、重聽及返回。另實測井字鍵結束。 |
| 4. L0 | 通過 | 2 進入勞檢指引。重聽、返回與掛斷可用。按 2 計為無效，到上限進 E0。 |
| 5. T1–T4 | 通過 | 各項均進入 T5，9 重播指定項，星號回 T0。1 結束，3 轉 L0。 |
| 6. H0 與接聽 | 通過 | 開放時段由 T5 的 2 進入 H0。對兩個可用分機振鈴、第二分機接聽，第一個未接分支收到 CANCEL。另驗證接通後的雙向 RTP。 |
| 7. 異常與重試 | 通過 | 模擬離線、SIP 486、響鈴不接及逾時取消。驗證 H2、受限重試、等待達上限以及分機釋放後可再次接聽。 |
| 8. 星期六、星期日 | 通過 | 有已註冊客服，照樣進 H1。 |
| 9. 假日、補班、暫停及時窗 | 通過 | 測試假日、暫停、17:00 邊界和午休阻擋轉接。明確配置的週六補班 09:00 開放轉接。 |
| 10. 返回、重聽、掛斷 | 通過 | 驗證 `*`、`9`、`#`、E0 與 SIP BYE。 |
| 11. 無效及沒有輸入 | 通過 | 兩次無效以及連續兩次無輸入均播放 E0 後掛斷。 |
| 12. 並行與資源 | 通過 | 以 4 通作為測試上限。四通同時有媒體、超出上限的來電被拒，結束後 active channels 回到 0。另將絕對通話上限設為 15 秒，確認播放選單期間仍會掛斷。 |
| 13. 容器重啟 | 通過 | 重啟前後比較 YAML、環境變數檔和抽測音檔，內容一致。重新註冊及試撥成功。公開版以相同流程驗證靜音 RTP。 |
| 14. 鑑別及外撥限制 | 通過 | 錯誤密碼、匿名、分機直撥、手機號和任意號碼遭拒。通話中 SIP REFER 遭拒，客服送出 SIP 302 時未跟隨目的地。模擬 FXO 驗證 7000、固定來源 IP、來源不符及不同 From 識別的來電。 |
| 15. 設定及語音驗證 | 通過 | 重複 YAML 鍵、錯誤日期、重疊時段、違反路由、缺檔、錯誤取樣率及將測試 WAV 複製為正式 WAV 均遭拒。 |

另外，以 PCMA 和 PCMU 各驗證 RTP 播放。管理介面驗證登入、CSRF 拒絕、無效排程不覆寫、有效排程儲存及實際重載 Asterisk。設定與錄音備份封存建立後可讀取。11 個 Python 單元測試和 15 個 SIP 案例均已通過。

## 重跑

```sh
python scripts/validate-config.py
python -m unittest discover -s tests -v
docker compose up -d --build --wait
python tests/probe-published.py
python tests/run-integration.py --jobs 4
```

可指定案例，例如 `python tests/run-integration.py fixed-fxo saturday suspended`。需要測管理介面時，以 `python scripts/admin.py --password-file .env.admin --initialize-password` 建立本機密碼檔，再執行 `python scripts/admin.py --password-file .env.admin`。在第二個終端執行 `python tests/probe-admin.py`。測試配置的輸入等待及振鈴時間較短，功能與正式 Dialplan 走相同的程式。

## 待驗證

- GCP 專案上的 Compute Engine 部署、核准的 VPN 路由、防火牆、跨網段雙向 RTP 及 IAP 登入。
- 實際安裝 HT813 或其他 FXO、接上中華電信市話，驗證來電顯示、DTMF、線路占用／掛斷偵測、斷電備援與還原原線路。
- 核定正式錄音及人工服務時段，裝載正式錄音，逐段試聽並用實際客服話機完成驗收。正式模式在排程未核定時關閉人工。
- 已測並行數量是 SIP 服務容量的本機驗證。單條實體類比市話的進線容量由電路及 FXO 通道數決定。
