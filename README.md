# 危險作業通報 IVR

Asterisk 22 LTS、PJSIP、Ubuntu 24.04 與 Docker Compose。正式部署目標為 GCP Compute Engine 私有 VM。測試可在本機完成，進線 7000 不需要 FXO。也可開啟 [GitHub Pages 語音試玩](https://fefe9487.github.io/dangerous-work-ivr/) 在瀏覽器操作按鍵流程。

## 本機啟動

需要 Docker Engine／Docker Desktop 搭配 Compose，以及主機 Python 3.11 以上。本專案不需要雲端帳號即可試撥。公開版示範模式會以短暫靜音占位，按鍵仍會經 Asterisk 處理。

```sh
python scripts/init-env.py
docker compose up -d --build --wait
docker compose ps
```

首次建置會從 Ubuntu 官方映像及 Asterisk 官方原始碼編譯，完成時間視 CPU 與網路而定。既有的 `.env` 會保留。從本機編輯器查看分機密碼，預設 SIP 和 RTP 僅綁定 IPv4 loopback。變更 `.env` 的端點、位址或密碼後，執行 `docker compose up -d --force-recreate --wait`，再重新註冊各分機。停止服務用 `docker compose down`。

| 設定 | SIP 測試話機 | 技術客服話機 |
| --- | --- | --- |
| 伺服器 | `127.0.0.1:5060` | `127.0.0.1:5060` |
| SIP 帳號及驗證 ID | `9001` | `2001` 或 `2002` |
| 密碼變數 | `SIP_PASSWORD_9001` | 對應的 `SIP_PASSWORD_2001` 或 `SIP_PASSWORD_2002` |
| 傳輸、媒體 | UDP，G.711 PCMU 或 PCMA，RFC4733 | 相同 |

可用 Linphone、MicroSIP 或其他標準 SIP 軟體電話。在同一台機器使用兩個用戶端時，讓它們各用不同的本地 SIP 埠，且都避開服務的 5060。停用 STUN、ICE 與 SIP ALG，註冊成功後由 9001 撥 `7000`。可按 `1 → 1 → 9 → 2 → *` 測 FAQ，或按 `3 → 1 → 2` 測人工路由。示範時程為臺北時間週一至週五 09:00–12:30、13:30–17:00，午休為 12:30–13:30。Windows 話機若顯示 `RFC2833`，應選 RTP events。跨設備測試時參照部署指南的私有 IP 設定。

- `1` 進入制度 FAQ，`2` 進入勞檢機構指引，`3` 進入技術自助排除。主選單 `0` 播報人工服務範圍後返回。
- 只有 T5 的 `2` 建立人工服務請求。H2 的 `1` 重試同一請求，重試前重新查服務時段。來電會同時呼叫可用的人工分機，由最先接聽者接通。
- 每個選單連續兩次無效或沒輸入時進入結束語，提示到職安署網站查詢並掛斷。計時從每段選單語音播放完畢起算，選單可用按鍵中斷。

## 本機瀏覽器試撥

IVR 在示範模式運行時，可另開終端機執行 `python tests/local_phone.py`，再從同一台電腦開啟 [試撥頁](http://127.0.0.1:8081/) 並按「撥打 7000」。網頁把按鍵送至本機 SIP 分機 9001，接收 Asterisk 回傳的 RTP。GitHub Pages 提供示範錄音、目前節點與可用按鍵。可用滑鼠或實體數字鍵盤操作。要測試與真人客服的雙向談話，使用上節的 SIP 軟體電話。

## 管理介面

在專案主機安裝 PyYAML 後執行 `python scripts/admin.py`。輸入至少 16 字元的管理密碼，開啟 [本機管理介面](http://127.0.0.1:8080/)，帳號為 `admin`。可用 `--port` 避開其他本機服務。介面可檢視容器健康狀態，編輯平日及週末時段、午休、國定假日、補班、臨時停接及維護開關。按「儲存排程」寫入 YAML，再按「套用已儲存的排程」重載正在執行的 Dialplan。Docker 操作透過管理者自己的本機 CLI 執行。遠端管理用 GCP IAP 的 SSH 隧道。

## 設定與錄音

| 檔案 | 用途 |
| --- | --- |
| `config/ivr.yaml` | 各節點與音檔對照、分機、接聽次數、輸入與通話上限。驗證器依需求的分流規格檢查按鍵，避免政策分支被誤接到客服。 |
| `config/business-hours.yaml` | 臺北時間的日排程、正式核定、暫停人工及維護語音開關。午休用兩段時窗表示。一段時窗包含開始、排除結束。 |
| `config/holidays.yaml` | 停班日期與補班時窗。暫停、核定未啟用與停班優先於補班。週末預設關閉。正式核定的週末時窗或補班是明確例外。 |
| `sounds/zh-TW/` | 由業務與技術權責單位核定的正式 WAV，以及核定的維護公告。 |
| `.env` | 所在環境、SIP 位址、端點開關與密碼。由初始化腳本產生並排除於 Git 和映像建置內容。 |

公開專案的 GitHub Pages 播放示範錄音，本機 SIP 預設以靜音示範。取得核定正式錄音後，放入 `sounds/zh-TW/`，依 `config/ivr.yaml` 的基本名逐項比對。

```sh
sh scripts/convert-audio.sh input.wav sounds/zh-TW/p1.wav
python scripts/validate-config.py --mode production
```

要替換已存在的正式音檔，先轉到暫存路徑，核對後再置換。PCM WAV 必須是 8 kHz、16-bit、Mono。正式模式只從 `sounds/zh-TW/` 搜尋，會拒絕缺檔、格式錯誤，或與隨附測試錄音逐位元相同的 WAV。正式核定旗標預設關閉人工接聽。

需要更新 GitHub Pages 的按鍵資料時，執行 `python scripts/export-pages-demo.py`，並將 `docs/routes.json` 連同設定一起提交。

驗證與備份可用 `python -m unittest discover -s tests -v`、`python tests/run-integration.py` 和 `sh scripts/backup-config.sh`。備份包含 YAML 與正式錄音，SIP 密碼另外保存在核准的秘密管理系統。測試結果、GCP 與 FXO 文件見下列連結。

- [GCP 部署與上線清單](docs/DEPLOYMENT.md)
- [HT813 及標準 FXO Gateway 設定](docs/FXO-SETUP.md)
- [測試報告](docs/TEST-REPORT.md)
