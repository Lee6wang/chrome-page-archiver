# Chrome Page Archiver

> [中文说明](#中文说明) | [English](#english)

A local desktop tool (Python / Tkinter) that attaches to a running Chrome instance via the Chrome DevTools Protocol (CDP), lets you pick a starting tab, crawls same-origin sub-pages with BFS, and saves each page as **MHTML** (optionally also PDF).

---

## English

### Features

- Attach to an already-open Chrome — no browser profile disruption
- List all open tabs and pick a starting point in the GUI
- BFS crawl of same-origin links up to a configurable depth and page limit
- Save pages as **MHTML** (single-file snapshots, openable in Chrome)
- Optional **PDF** export via CDP `Page.printToPDF`
- Optional download of static assets (images, ZIPs, etc.) to `assets/`
- Non-blocking UI — crawl runs in a background thread
- Per-run `manifest.json` + `manifest.csv` with URL, title, path, status

### Requirements

- Python 3.10+
- Google Chrome (any recent version)
- ChromeDriver is managed automatically by Selenium 4.6+

### Installation

```bash
pip install -r requirements.txt
```

### Usage

**Step 1 — Launch Chrome in remote debugging mode**

```powershell
# Windows (PowerShell)
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
    --remote-debugging-port=9222 `
    --user-data-dir=C:\ChromeDebugProfile
```

> Close any existing Chrome windows first. The `ChromeDebugProfile` directory keeps this session separate from your normal profile.

**Step 2 — Open the pages you want to archive** in the debug Chrome window.

**Step 3 — Run the tool**

```bash
python main.py
```

**Step 4 — In the GUI**

1. Click **Connect Chrome** (default `127.0.0.1:9222`)
2. Select a starting tab from the list
3. Choose an output directory via **Browse…**
4. Adjust crawl parameters (see table below)
5. Click **Start Archiving**

### Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| Max Depth | 2 | BFS levels (0 = current page only) |
| Max Pages | 50 | Upper limit on page-type records |
| Extra Wait (s) | 1.5 | Extra seconds after `readyState=complete` |
| Timeout (s) | 15 | Max seconds to wait for a page to load |
| Export PDF | off | Also print each page to PDF |
| Download Assets | on | Save same-origin images/ZIPs/etc. to `assets/` |

### Output Structure

```
<output_dir>/
    mhtml/          Page snapshots (drag into Chrome to view)
    pdf/            PDF exports (if enabled)
    assets/         Static file downloads (if enabled)
    manifest.json   Full record (URL, title, local path, status)
    manifest.csv    Same data in CSV format
```

### Known Limitations

- Do not manually switch Chrome tabs while a crawl is running
- Dynamically loaded content (infinite scroll, etc.) is not triggered automatically
- Only same-origin links are followed (strict `netloc` comparison)

---

## 中文说明

### 功能特性

- 接管已运行的 Chrome，无需重启浏览器或切换 Profile
- GUI 中列出所有已开启标签页，选择归档起点
- 以 BFS 方式爬取同域子页面，深度和页面数量可配置
- 将页面保存为 **MHTML**（单文件快照，可直接用 Chrome 打开）
- 可选 **PDF** 导出（通过 CDP `Page.printToPDF`）
- 可选下载同域静态资源（图片、ZIP 等）到 `assets/` 目录
- 后台线程运行，界面不卡死
- 每次归档生成 `manifest.json` + `manifest.csv`，记录 URL、标题、路径、状态

### 环境要求

- Python 3.10+
- Google Chrome（近期版本均可）
- ChromeDriver 由 Selenium 4.6+ 自动管理，无需手动下载

### 安装

```bash
pip install -r requirements.txt
```

### 使用步骤

**第一步 — 以调试模式启动 Chrome**

```powershell
# Windows PowerShell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
    --remote-debugging-port=9222 `
    --user-data-dir=C:\ChromeDebugProfile
```

> 请先完全关闭已有的 Chrome 窗口。`ChromeDebugProfile` 是独立的用户数据目录，不影响你的主 Chrome 配置。

**第二步 — 在刚打开的调试 Chrome 中，手动打开需要归档的网页。**

**第三步 — 启动工具**

```bash
python main.py
```

**第四步 — 在界面中操作**

1. 点击 **连接 Chrome**（默认 `127.0.0.1:9222`）
2. 在标签页列表中选择起始页面
3. 点击 **浏览…** 选择输出目录
4. 调整爬取参数（见下表）
5. 点击 **开始归档**

### 参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| 最大深度 | 2 | BFS 层数（0 = 仅当前页） |
| 最大页面数 | 50 | 页面类型记录的数量上限 |
| 额外等待 (s) | 1.5 | `readyState=complete` 后再等待的秒数 |
| 超时 (s) | 15 | 单页加载的最长等待秒数 |
| 导出 PDF | 关 | 同时将每页打印为 PDF |
| 下载静态文件 | 开 | 将同域图片/ZIP 等保存到 `assets/` |

### 输出目录结构

```
<输出目录>/
    mhtml/          页面快照（拖入 Chrome 即可查看）
    pdf/            PDF 导出文件（启用时生成）
    assets/         静态文件下载（启用时生成）
    manifest.json   完整归档记录（URL、标题、本地路径、状态）
    manifest.csv    同上，CSV 格式，可用 Excel 打开
```

### 已知限制

- 归档期间请勿手动切换 Chrome 标签页
- 动态加载内容（无限滚动等）不会自动触发
- 仅跟踪同域（相同 `netloc`）链接，跨域链接会被跳过

---

## License

Apache 2.0 — see [LICENSE](LICENSE)
