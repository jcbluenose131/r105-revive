# R105-Revive Studio

**LG 360 CAM（R105）跨機可攜桌面縫合工作台、球面 metadata 注入器，以及零安裝 SD 卡網頁遙控器。**

R105-Revive Studio 把一台被遺棄的 LG 360 CAM 重新變成現代化的 360 影片生產線：
從相機拉回原始雙魚眼素材、縫合成等距柱狀（equirectangular）360 影片、注入 Google
Spatial Media V2 metadata 讓手機與 YouTube 真正以 360 播放，再用原生 WebGL
ray-casting 預覽重構（reframe）成直式短影音。另有零依賴的網頁遙控器放在相機的
microSD 卡上，讓你可以用手機瀏覽器直接操控相機。

> MIT 授權。本儲存庫所有演算法皆為原創實作。

![Web Studio 主控台](docs/studio_demo.png)

---

## 核心能力

| 模組 | 說明 |
| --- | --- |
| **匯入與檔案管理** | 無黑窗以 Windows Shell COM 走 MTP 拉檔與刪檔（R105 沒有磁碟代號）、Windows 原生 `FolderBrowserDialog`、可移除式 microSD 讀卡機自動偵測、拖曳上傳、320px FFmpeg 縮圖、單筆/批次刪除與 Explorer 檔案定位。 |
| **Probe** | `ffprobe` 結構報告輸出到 calibration 資料夾，並以 `mtime+size` 快取加速掃描。 |
| **Encoder** | 對 `h264_nvenc / h264_qsv / h264_amf / h264_videotoolbox / libx264` 各跑 1 幀實測並套用高畫質碼率控制（`-global_quality 18` / `-cq 18` / `-crf 17`），完整保留原廠 16.9 Mbps 畫質細節。 |
| **VRAM lock** | 選用 `127.0.0.1:18899` 的 TCP JSON-Lines 顯存鎖，僅在選到 NVIDIA 編碼器時啟用，連不上即 Fail-Open。 |
| **Stitch (`v1.2.0`)** | 16-bit LUT `remap` ＋ `14°` 餘弦羽化 `maskedmerge`（全 `gbrp` 色彩通道無色帶），徹底消除 ±90° 硬切割接縫與斜線，附接縫 200% 放大與曝光平衡。 |
| **Metadata** | 純 Python MP4 Spatial Media V2（`st3d` + `sv3d`）注入，含 `stco`/`co64` chunk offset 重算，以及 JPEG `GPano` XMP 注入。 |
| **Reframe** | 依據長寬比精確配對 `h_fov + v_fov` 輸出一般平面 `16:9 / 9:16 / 1:1` 影片，強制立體聲 AAC 48 kHz，徹底消除直式人臉拉長變形。 |
| **Web Studio (`v1.2.0`)** | 無終端黑窗三欄暗房工作台（`127.0.0.1:18950`），具備三模式預覽（相機原檔即時雙魚眼羽化 360°＋成品 360°/小行星＋平面裁切獨立影片播放器）與保證退出導引。 |
| **SD web remote** | 部署於相機 microSD 的 OLED 友善零依賴頁面，透過相機 OSC 介面驅動。 |

搭配使用的 64-bit 原生 Android 手機 App（GPL-3.0）：[`jcbluenose131/r105-opencompanion-android`](https://github.com/jcbluenose131/r105-opencompanion-android)。

---

## 架構

```mermaid
flowchart LR
    subgraph Camera[LG 360 CAM / microSD]
        OSC[OSC 控制 API]
        MTP[MTP / WPD 裝置]
    end

    subgraph Desktop[桌面工作站]
        CLI[r105 CLI]
        Studio[FastAPI Web Studio :18950]
        Ingest[ingest mtp_windows / folder]
        Media[media encoder / stitcher / metadata / reframe]
        Lock[hooks vram_lock :18899]
        Player[WebGL ray-casting 播放器]
    end

    subgraph Device[手持裝置]
        Remote[sd_web_remote 頁面]
    end

    MTP --> Ingest
    Ingest --> Media
    CLI --> Media
    Studio --> Media
    Media --> Player
    Media -.->|僅 *_nvenc| Lock
    OSC <--> Remote
    Remote -.->|無線區網| OSC
```

---

## 安裝

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows
.venv/bin/python -m pip install -e ".[dev]"        # macOS / Linux
cp .env.example .env
```

請修改 `.env` 的 `R105_MEDIA_ROOT` 指向可寫入的媒體資料夾；
程式碼不會寫死任何機器專屬路徑。

## 使用

```bash
.venv/Scripts/r105 doctor                 # 檢查 ffmpeg、編碼器與媒體根目錄
.venv/Scripts/r105 pull --source mtp      # 直接從相機拉檔
.venv/Scripts/r105 pull --source folder --path ~/Footage
.venv/Scripts/r105 probe ~/R105_Media/raw --json
.venv/Scripts/r105 stitch sample_dual_fisheye.mp4 --audio-mode copy
.venv/Scripts/r105 reframe sample_dual_fisheye_360.mp4 --aspect 9:16
.venv/Scripts/r105 tag-photo sample_photo.jpg     # 為 360 照片補寫 GPano XMP
.venv/Scripts/r105 studio                 # 開啟 http://127.0.0.1:18950
```

### 一鍵啟動

* Windows：`start_studio.bat`
* macOS / Linux：`./start_studio.sh`

### Windows 可攜版（免裝 Python、免安裝 — `v1.2.0`）

`R105-Revive-Studio-Portable-win64.zip` 是自帶所有相依的 **無黑窗（`console=False` + `CREATE_NO_WINDOW`）** 桌面軟體包。

1. 解壓縮到任意位置（可於 [Releases](../../releases) 下載）。
2. 雙擊 `R105-Revive-Studio.exe`：全程不彈出終端機黑框，若背景已啟動則直接喚起瀏覽器分頁（單實例複用）。
3. 使用完畢點擊右上角 **關閉工作台**：前端立即釋放影音串流、後端確保 `exit 0`（`Connection: close`），畫面顯示明確提示可安全拔除 USB 線（Windows MTP/WPD 閒置時無需右下角「安全移除硬體」）並關閉分頁。

可攜包若含 `ffmpeg/` 子資料夾即為開箱即用；若未附帶，請把 `ffmpeg.exe` 與
`ffprobe.exe` 放進執行檔旁的 `ffmpeg/` 資料夾（或加入系統 `PATH`）後重新啟動。
缺少 FFmpeg 時 Web Studio 會顯示清楚的提示橫幅。

重新建置可攜包：

```bash
.venv/Scripts/python -m pip install -e ".[dev]"
powershell -File packaging/build_portable.ps1
```

![Web Studio 主控台](docs/studio_demo.png)

![SD 卡網頁遙控器](docs/remote_demo.png)

### 部署 SD 卡網頁遙控器

```bash
.venv/Scripts/r105 deploy-sd --dest /media/e/app
```

遙控頁完全離線：零 CDN、零 web font、零追蹤。

---

## Web Studio API

| 端點 | Method | 用途 |
| --- | --- | --- |
| `/api/system` | GET | 編碼器、ffmpeg 健康度、媒體根目錄、可用空間、MTP 裝置、可攜模式 |
| `/api/system/pick-folder` | POST | 開啟 Windows 原生最上層資料夾挑選器 |
| `/api/system/shutdown` | POST | 強制保證後端乾淨關閉（`Connection: close`） |
| `/api/ingest/mtp` | POST | 從已連線相機拉檔 |
| `/api/ingest/mtp/files` | GET | 檢視相機 MTP 檔案與本機同步狀態（`already_pulled`） |
| `/api/ingest/mtp/delete` | POST | 從已連線相機記憶卡永久刪除選取原檔 |
| `/api/ingest/drives` | GET | 自動偵測可移除式 microSD 讀卡機與 DCIM 數量 |
| `/api/ingest/folder` | POST | 匯入資料夾 |
| `/api/media` | GET | 列出 raw / stitched / reframe 素材（含快取 probe 資訊） |
| `/api/files/upload` | POST | 拖曳上傳 `.mp4`/`.jpg` 至媒體庫 |
| `/api/files/thumb/{bucket}/{filename}` | GET | 產生並快取 320px JPEG 縮圖 |
| `/api/files/reveal` | POST | 在 Windows Explorer 選取顯示檔案 |
| `/api/files/delete-batch` | POST | 批次刪除本地檔案與縮圖快取 |
| `/api/files/{bucket}/{filename}` | GET / DELETE | 支援 Range 串流或單筆刪除 |
| `/api/probe` | POST | 探測單一檔案 |
| `/api/calibration` | GET / POST | 讀寫校準設定 |
| `/api/calibration/preview` | POST | 單幀縫合預覽與接縫放大圖 |
| `/api/jobs/stitch` | POST | 排程縫合工作 |
| `/api/jobs/reframe` | POST | 排程重構工作 |
| `/api/jobs/{job_id}` | GET | 工作狀態 |
| `/api/files/{bucket}/{filename}` | GET | 支援 Range 的媒體串流 |

---

## 球面 Metadata

`inject_video_360_metadata()` 會就地重寫 `moov` atom：

* 建立 `st3d`（stereo mode）與 `sv3d`（`svhd` + `prhd` + `equi`）box，
* 注入視軌的 sample entry，
* 重算所有父層 container 長度，
* 當 `moov` 位於 `mdat` 之前時位移 `stco`/`co64` chunk offset。

`inject_photo_gpano_metadata()` 寫入帶 `GPano` 投影資訊的 XMP `APP1` 區段。

---

## SD 卡網頁遙控器

`sd_web_remote/` 由相機本身的 OSC HTTP 介面提供：

* `GET /osc/info` 取得可用 API 清單，
* `POST /osc/commands/execute` 下達 `camera.startSession`、`camera.setOptions`、`camera.takePicture`、`camera.startCapture`、`camera.stopCapture`，
* `POST /osc/state` 每 2 秒輪詢電量與錄影狀態。

UI 為 OLED 而生：純黑背景、錄影中四邊呼吸紅框、大按鍵集中在螢幕下半部 40%、
19 分 15 秒錄影長度警示、實體按鍵與 LED 速查抽屜，以及一鍵匯出 OSC JSON 診斷檔。
網址加上 `?mock=1` 即可完全離線測試。

---

## 開發

```bash
.venv/Scripts/ruff check src tests
.venv/Scripts/pytest -v
```

## 授權

MIT，詳見 [LICENSE](LICENSE)。

English version: [README.md](README.md)。
