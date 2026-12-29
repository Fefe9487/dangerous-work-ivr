# Grandstream HT813 與標準 FXO Gateway

以下為待實機驗收的設定。正式市話與設備變更須經線路權責單位核准並安排停機窗口。以 HT813 韌體顯示欄名為準。 [HT813 Administration Guide](https://documentation.grandstream.com/knowledge-base/ht813-administration-guide/) · [HT813 User Guide](https://documentation.grandstream.com/knowledge-base/ht813-user-guide/)

## HT813 的 PSTN 進線

以電話線把原類比市話接到標示為 `LINE/FXO` 的插孔。若有核准的備援話機，接到 `PHONE/FXS`。Ethernet 接到提供核准 VPN 路由的隔離網段，使用固定或 DHCP 保留的來源 IP。在 GCP 的 IVR 設定啟用 `fxo1001`，輸入實際會出現在 VM 的來源 IPv4，並讓防火牆只允許核准的來源。

| HT813 欄位 | 設定 |
| --- | --- |
| FXO Port → Primary SIP Server | GCP VM 私有 IPv4，SIP 埠 5060。若配置要求，填入 `<私有 IP>:5060`。 |
| FXO Port → SIP User ID | `fxo1001` |
| FXO Port → Authenticate ID / Password | `fxo1001` / `SIP_PASSWORD_FXO1001` 對應的值 |
| FXO Port → SIP Registration | Yes，套用後在 Status → Port Status 確認已註冊。 |
| FXO Port → SIP Transport | UDP，位於核准 VPN 或專網內。維持 SIP 來源位址穩定。 |
| Basic Settings → Unconditional Call Forward to VoIP | User ID 設 `7000`，SIP Server 和埠使用同一內部 IVR 伺服器。 |
| FXO Port → PSTN Ring Thru FXS | 專線直入 IVR 可先設 No。若組織要本地電話先響，另核定 FXS 響鈴及備援流程。 |
| FXO Port → Number of Rings | 測試先試 2–4 響，核對來電顯示取得時間後決定。韌體與線路調整需實測。 |
| DTMF | Send DTMF 選 RTP events，HT813 介面通常標為 RFC2833。確認兩端協商 telephone-event，關閉會造成重複數字的並行 in-audio／SIP INFO。 |
| Preferred Vocoder | G.711 A-law 或 μ-law。依採用的編碼測試雙向音訊。 |
| NAT Traversal / RTP | 私有路由 VPN 優先，關閉不適用的 STUN、UPnP 與 SIP ALG。容器端 SIP UDP 5060、RTP UDP 10000–10063，閘道端 RTP 依其韌體配置並由兩側 ACL 確認。 |
| VoIP → PSTN | 清空 Forward to PSTN 和 PSTN 外撥路由。FXS VoIP 帳號如無需求則停用。 |
| 裝置管理 | 更改預設管理密碼。管理頁限管理網段。停用未核准的雲端管理、遠端佈署或自動配置服務。 |

SIP 註冊使用 `fxo1001`。設備同時以固定 VPN 位址辨識進線，便於處理 From 使用來電號碼的裝置。INVITE 仍驗證帳密，允許的目的地只有 7000。設備實測時確認來電 INVITE 接到 401 後確實用 FXO Authenticate ID 重新送出。 [Asterisk PJSIP 驗證](https://docs.asterisk.org/Configuration/Channel-Drivers/SIP/Configuring-res_pjsip/PJSIP-Authentication/)

## 台灣類比線路驗收及回復

1. 跟中華電信確認實際電路的來電顯示方式、到達時序及掛斷監督訊號。對照閘道器的 PSTN CID 選項設定。至少用中華電信市話、手機各撥一通，查看由權責人員核准的暫時測試觀察，測隱藏號碼也能進 IVR。
2. 從外線撥入測 `1`、`0`、`9`、`*`、`#`，確認類比到 SIP 的 DTMF 每按一次只出現一次。測早掛、語音中掛斷、客服接通後從兩端各掛一次，再測下一通可立即接入。
3. 用設備的 Current Disconnect、PSTN Disconnect Tone Detection 或其他當線支援的監督設定，檢查 SIP BYE、類比埠釋放與下次響鈴。使用電信商確認的參數及實測結果，逐項變動。保存核定結果與設備備份。
4. 測網路中斷、註冊失敗及閘道器斷電。若有 FXS 備援，現場驗證當前韌體、接線和各故障模式是否確實接回原線。回復時依事前拍照與標記把原市話從 FXO 拔除並接回原類比電話，試入話、撥出與來電顯示，再通知線路管理人員。
5. 逐條核對進線數與 FXO 通道。單條類比線路一次只能占用一個 FXO 通道，SIP 並行容量由不同資源決定。

其他廠牌按同一原則配置。每條 FXO 通道須有核准的入站路由、SIP 端點帳密及來源位址，將 PSTN 來話固定送到 7000。多條實體線路新增獨立端點時，依本專案權責範圍更新配置和 ACL，並逐條測試號碼顯示、掛斷與回復。
