# 图片浏览器

移动端优先的本地图片浏览 Web 应用。以单列瀑布流随机展示目录中的图片，支持原图查看、同组连看、左滑删除。后端 FastAPI + 纯 HTML/JS/CSS 前端，无框架、无构建步骤。

## 功能

- **目录浏览**：选择根目录或子目录，递归扫描图片；可配置 `allowed_root` 限制访问范围
- **随机排序**：Fisher-Yates 洗牌，支持 `seed` 参数复现同一顺序
- **虚拟列表**：长列表只渲染可见区域，滚动流畅
- **懒加载缩略图**：IntersectionObserver + 内存生成 WebP；从响应头读取宽高/大小后动态调整卡片高度
- **原图查看**：双击进入全屏查看器，双指缩放、双击放大
- **同组浏览**：按文件名前缀识别同目录下的系列图，胶片条切换、左右滑动翻页
- **删除**：左滑露出删除按钮，确认后从磁盘删除

## 快速开始

### 环境要求

- Python 3.10+（3.11+ 内置 `tomllib`；更低版本通过 `tomli` 解析配置）

### 安装与启动

```bash
# 创建并激活虚拟环境（首次）
python -m venv venv

# Windows
venv\Scripts\activate

# Linux / macOS
source venv/bin/activate

pip install -r requirements.txt

# 启动（任选其一）
python -m server.main
# Windows: start.bat
# Linux:   chmod +x start.sh && ./start.sh          # 后台运行，已启动则自动重启
#          ./start.sh stop | status | restart
```

浏览器访问 http://localhost:8000（端口以 `config.toml` 为准）。

## 配置

编辑项目根目录 `config.toml`（修改后无需重启，每次请求重新读取）：

| 配置项 | 说明 |
|--------|------|
| `server.host` | 监听地址，默认 `0.0.0.0` |
| `server.port` | 监听端口，默认 `8000` |
| `app.allowed_root` | 允许浏览的根路径；留空则 Windows 列出盘符、Unix 为 `/` |
| `app.thumbnail_size` | 瀑布流缩略图最长边（像素），默认 `300` |
| `app.path_prefix` | 预留项，当前版本未在代码中使用；反代由 Nginx 剥离前缀即可 |
| `scan.extensions` | 参与扫描的图片扩展名列表 |

## Nginx 反代

将外部路径转发到本服务根路径（应用根路径 `/` 直接返回 `index.html`，不做重定向，避免反代丢路径）：

```nginx
location /imgbrowser/ {
    proxy_pass http://127.0.0.1:8000/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
```

## API 概览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/roots` | 列出可选根目录 |
| GET | `/api/dirs?path=` | 列出子目录 |
| POST | `/api/select` | 选择目录并扫描入库缓存；body: `{"path":"...","random":true,"offset":0,"limit":100}`，仅返回一页 |
| GET | `/api/images?offset=&limit=&seed=&random=` | 分页读取当前目录图片（默认 `limit=100`，最大 500）；优先命中 `app.state` 扫描缓存 |
| GET | `/api/images/{id}/group` | 同目录同前缀图片组 |
| DELETE | `/api/images/{id}` | 删除图片 |
| GET | `/api/thumbnail/{id}?w=` | 瀑布流缩略图；`w` 为展示宽度（设备像素），实际尺寸为 `min(thumbnail_size, w)`。原图已不超过目标尺寸时返回原文件。响应头 `X-Image-Width/Height/Size` |
| GET | `/api/filmstrip/{id}` | 胶片条缩略图（128px 边长） |
| GET | `/api/original/{id}` | 原图 |

图片 `id` 为相对路径的 base64url 编码。所有文件访问均经 `is_subpath()` 校验，防止路径遍历。

## 项目结构

```
imgbrowser/
├── config.toml              # 唯一配置源
├── requirements.txt
├── start.bat / start.sh     # 快捷启动脚本
├── server/
│   ├── main.py              # FastAPI 入口
│   ├── config.py            # 加载 config.toml
│   ├── routes/
│   │   ├── images.py        # 目录与图片列表、删除、同组
│   │   ├── thumbnail.py     # 缩略图 / 胶片条
│   │   └── original.py      # 原图
│   ├── services/
│   │   ├── scanner.py       # 扫描、ID 编解码、目录列表
│   │   ├── thumbnail.py     # Pillow 内存生成 WebP
│   │   ├── shuffle.py       # 种子洗牌
│   │   └── groups.py        # 同组前缀识别
│   └── utils/
│       ├── path.py          # 路径安全
│       ├── image_path.py    # 解析图片 ID
│       └── mime.py          # MIME 映射
└── static/
    ├── index.html
    ├── css/style.css
    └── js/app.js
```

## 设计要点

1. **扫描轻量**：`scan_images` 只匹配扩展名，不读尺寸；元数据在生成缩略图时获取
2. **扫描深度上限**：选中目录为第 1 层，最多扫描 3 层（含自身；更深子目录中的图片不收录）
3. **缩略图不落盘**：每次请求内存生成，无磁盘缓存目录
4. **状态在内存**：当前目录保存在 `app.state.base_dir`，进程重启后需重新选择
5. **扫描缓存 + 分页**：`POST /api/select` 扫描一次写入 `app.state.image_cache`；后续 `GET /api/images` 按 `offset/limit` 切片，不再反复 `os.walk`。删除会在缓存中留下墓碑，列表长度与下标保持不变，重新选择目录会清空并重建缓存
6. **系统目录屏蔽**：扫描与目录列表会跳过 Windows / Unix 常见系统目录

## 依赖

- [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/)
- [Pillow](https://python-pillow.org/) — 缩略图
- [tomli](https://github.com/hukkin/tomli) — Python &lt; 3.11 时解析 TOML
