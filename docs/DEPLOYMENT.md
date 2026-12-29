# GCP Compute Engine 部署

## 在測試專案建立私有 VM

在核准的 GCP 專案採用 Ubuntu 24.04 LTS x86-64、固定的私有 IPv4、無外部 IPv4。可由 2 vCPU、4 GB RAM 起步，並依 SIP 壓測及實際來話調整。例子使用臺灣區域，網路、子網及 VPN 由網路管理人員依核准設計準備。VM 可經 Cloud NAT 出站取得套件與映像，客服 SIP 流量則走 Cloud VPN 或核准的專用網路。SSH 經 IAP，綁定最小權限的 IAM 與 OS Login。 [Compute Engine 私有 VM SSH](https://docs.cloud.google.com/compute/docs/connect/ssh-internal-ip) · [Cloud VPN 防火牆規則](https://docs.cloud.google.com/network-connectivity/docs/vpn/how-to/configuring-firewall-rules)

以下變數由 GCP 管理者指定。子網和位址須互相匹配。選用已有的 VM 時可直接進入安裝步驟。

```sh
gcloud compute instances create "$IVR_VM" \
  --project="$IVR_PROJECT" --zone="$IVR_ZONE" --subnet="$IVR_SUBNET" \
  --private-network-ip="$IVR_PRIVATE_IP" --no-address \
  --machine-type=e2-medium --image-family=ubuntu-2404-lts-amd64 \
  --image-project=ubuntu-os-cloud --boot-disk-size=25GB \
  --tags=ivr-sip --metadata=enable-oslogin=TRUE --no-service-account

gcloud compute firewall-rules create ivr-from-approved-vpn \
  --project="$IVR_PROJECT" --network="$IVR_NETWORK" --direction=INGRESS \
  --allow=udp:5060,udp:10000-10063 --target-tags=ivr-sip \
  --source-ranges="$IVR_ALLOWED_SIP_CIDRS"

gcloud compute firewall-rules create ivr-ssh-from-iap \
  --project="$IVR_PROJECT" --network="$IVR_NETWORK" --direction=INGRESS \
  --allow=tcp:22 --target-tags=ivr-sip --source-ranges=35.235.240.0/20

gcloud compute ssh "$IVR_VM" --project="$IVR_PROJECT" --zone="$IVR_ZONE" --tunnel-through-iap
```

`IVR_ALLOWED_SIP_CIDRS` 使用 FXO 與核准客服／測試端的 VPN 來源，盡量縮至單機或實際範圍。檢查 VPC 中較高優先順序的政策及寬鬆的子網預設規則。雲端防火牆搭配 Docker 所在主機的防火牆；若使用 Docker iptables backend，主機需在 Docker 轉發路徑控制來源。只設定 UFW 可能無法限制 Docker 已發布的埠。 [IAP TCP 轉送設定](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding) · [Docker 封包過濾](https://docs.docker.com/engine/network/packet-filtering-firewalls/)

## 安裝與啟動

1. 依 Docker 官方倉庫方式安裝 Docker Engine 和 Compose plugin。另裝 `git`、`python3` 和 `python3-yaml`，用專案核准的方式將 Git 專案放在 VM。 [Ubuntu Docker Engine 安裝](https://docs.docker.com/engine/install/ubuntu/) · [Docker Compose plugin](https://docs.docker.com/compose/install/linux/)
2. 在目錄執行 `python3 scripts/init-env.py`。把 `IVR_BIND_IP`、`IVR_ADVERTISE_IP` 都設成上述可由 VPN 存取的 VM 私有 IP。常規 bridge 部署保留 `IVR_LOCAL_NET=`，只有需要啟用額外的 SIP 容器側本地 CIDR 才設定。SIP 與 RTP 映射保持同埠，跨網段使用核准的 VPN 路由。
3. 試車先用 `IVR_MODE=demo`、`IVR_ENABLE_TEST_CALLER=yes`。啟動 `docker compose up -d --build --wait` 後，讓 VPN 上的兩部話機向 VM 私有 IP 註冊。公開版示範的 IVR 提示為靜音，可搭配文字試玩頁查看按鍵流程。分別驗證 PCMA、PCMU、RFC4733、雙向語音、資源釋放與拒絕未授權來源。
4. 正式切換前放入核定錄音、設定核定時窗與當年度假日／補班，再設 `IVR_MODE=production`、`IVR_ENABLE_TEST_CALLER=no`。啟用實體 FXO 時設 `IVR_ENABLE_FXO=yes`、`IVR_FXO_SOURCE_IP=<設備經核准網路呈現的來源 IPv4>`。確保 FXO 帳密和客服帳密不同。正式上線依核准的變更時間操作。
5. 執行 `python3 scripts/validate-config.py --mode production` 和 `docker compose up -d --force-recreate --wait`。端點或傳輸設定異動要重建容器。只改時程、節點 WAV 對照及公告開關可執行 `docker compose exec -T ivr python3 /app/scripts/generate-dialplan.py --reload`。

管理介面在 VM 只聽 127.0.0.1。將工作站和 VM 端都用 8080，例如下列 IAP 隧道。可在 VM 的權限受控工作階段執行 `python3 scripts/admin.py`，並由工作站瀏覽器開啟 `http://127.0.0.1:8080/`。管理帳密經工作站本地連接及加密 SSH 通道傳輸。

```sh
gcloud compute ssh "$IVR_VM" --project="$IVR_PROJECT" --zone="$IVR_ZONE" \
  --tunnel-through-iap -- -N -L 8080:127.0.0.1:8080
```

## 維護

- 映像採 Docker Official Ubuntu 24.04 的固定 manifest digest，以及 Asterisk 22.12.0 官方 tarball 和固定 SHA-256。PJSIP 使用 Asterisk 的 bundled PJPROJECT，OS 套件從簽章驗證的 Ubuntu 24.04 倉庫取得。重新驗證更新的 digest、來源與安全公告後，先在測試環境建置並重跑驗收。 [Ubuntu Official Image](https://hub.docker.com/_/ubuntu) · [Asterisk 官方版本庫](https://downloads.asterisk.org/pub/telephony/asterisk/releases/)
- 支援 `docker compose restart ivr` 及 `restart: unless-stopped`。健康檢查失敗由監控告警後檢查 `docker compose logs --tail 50`。Docker restart policy 會處理程序退出；容器僅進入 unhealthy 時需操作員或外部監控處理。
- 以 `sh scripts/backup-config.sh` 封裝設定與正式語音，核對封存內容並移至核准儲存位置。憑證由秘密管理系統另行備援。復原時先在空白目錄解包驗證，保留當前版本，將核對後的配置和正式錄音一併還原，重建容器並驗證。
- 日誌僅向容器記錄錯誤，採有限大小輪替，正常來話 Caller ID 在進入 IVR 時改為 7000。維運期間避免開啟 PJSIP 封包記錄。若因故障需暫時排查信令，依核准程序限制期間、範圍與留存。

## 上線確認清單

- 核對開場、FAQ、L0、技術提示、服務時段、假日、補班及維護公告均已核定並人工試聽。
- 核對 GCP 專案、私有 IP、來源 CIDR、VPN 路由、移除寬鬆規則、SSH/IAP 權限與機關核准設備／供應來源。
- 確認停用 `9001`、未開啟測試時鐘或追蹤，AMI、ARI、HTTP 和管理介面未對網路發布。確認錄音、轉文字、CDR、CEL 未啟用。
- 確認憑證各自獨立，管理端妥善保管秘密。驗證無效密碼、匿名 SIP、未授權轉接及任意外撥被拒。
- 實機驗證雙向媒體、超時、週末／補班、忙線、客服離線、實體掛斷、來電顯示、設備斷電和還原原線路。
