# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

瀑布流图片浏览器，移动端优先。FastAPI 后端 + 纯 HTML/JS/CSS 前端，无框架、无构建工具。

## 常用命令

```bash
# 激活虚拟环境 (Windows)
venv\Scripts\activate

# 安装依赖
pip install -r requirements.txt

# 启动服务
python -m server.main

# 安装测试依赖并运行
pip install -r requirements-dev.txt
pytest
pytest tests/test_api.py -k "test_delete_keeps_tombstone"
```

无 linter/formatter 配置。如需添加，建议 ruff（lint+format 一体）。

## 架构

### 后端 (FastAPI)

**入口**: `server/main.py` — 创建 FastAPI app，挂载路由和静态文件。注意根路径 `/` 直接返回 `index.html`（不做重定向，避免反代路径丢失）。

**配置**: `server/config.py` — 从项目根目录 `config.toml` 加载，Python <3.11 回退到 `tomli`。每次调用 `load_config()` 重新读取（无缓存）。

**路由** (`server/routes/`):
- `images.py` — `/api/roots`, `/api/dirs`, `/api/select`, `/api/images`（`offset`/`limit` 分页）, `/api/images/{id}/group`, `DELETE /api/images/{id}`；扫描结果缓存在 `app.state.image_cache`，删除后保留墓碑以免分页下标前移
- `thumbnail.py` — `/api/thumbnail/{id}`（瀑布流，响应头元数据；`w` 为展示宽度）, `/api/viewer/{id}`（查看器预览，最长边 `viewer_size`）, `/api/filmstrip/{id}`（胶片条 128px）。生成失败时回退读取原文件，读文件在线程中执行，文件已消失则 404
- `original.py` — `/api/original/{id}` 原图

**服务** (`server/services/`):
- `scanner.py` — `os.walk` 递归扫描（选中目录为第 1 层，最多 3 层，不跟随目录符号链接）；base64url 编码相对路径为 ID；扫描时跳过系统敏感目录。自然排序只把 ASCII 数字当作数值
- `thumbnail.py` — Pillow 内存生成 WebP，不写磁盘
- `shuffle.py` — Fisher-Yates 洗牌，支持 seed（SHA256 哈希后喂给 `random.Random`）
- `groups.py` — 同目录下按文件名前缀识别同组图片，`find_group_members()`

**工具** (`server/utils/`):
- `path.py` — `is_subpath()` 防路径遍历
- `image_path.py` — `resolve_image_path()` 解析 ID 并校验
- `mime.py` — 扩展名 → MIME；实际允许的格式是配置扩展名与 jpg/jpeg/png/webp 的交集

**状态管理**: 当前选中目录存于 `app.state.base_dir`（内存，重启丢失，无持久化，进程内各请求共享）。图片列表扫描结果缓存在 `app.state.image_cache`；`/api/select` 重建缓存并递增 `select_generation`，过期扫描不得覆盖新缓存。`DELETE` 将对应项标为墓碑并保留原下标，分页接口按稳定列表切片。扫描、分组和路径解析通过 `asyncio.to_thread` 离开事件循环。

### 前端 (`static/`)

纯 vanilla JS（IIFE，`'use strict'`），无框架无构建。

- `js/app.js` — 虚拟列表（按 `total` 占位，滚动时按页拉取 `offset/limit`）；切换目录用世代号丢弃过期分页和缩略图回调；重叠渲染只保留最后一次结果；重建条目时保留已测高度；懒加载缩略图并动态调高，失败响应不按图片解码；左划删除；双击原图查看器（双指缩放），加载失败时提示；同组胶片条与左右滑动翻页，重建胶片条前取消旧节点观察
- `css/style.css` — CSS 变量暗色主题，单列布局 `max-width: 800px`
- `index.html` — 单页，screen 切换（welcome → browse），modal 弹窗

### 关键设计决策

1. **图片 ID 编码**: 相对路径 base64url 编码，避免 URL 中的特殊字符问题
2. **路径安全**: 所有文件操作前必须 `is_subpath()` 校验，防止 `../` 遍历。读取和删除还校验允许的扩展名与扫描深度。删除符号链接时移除链接路径本身
3. **缩略图纯内存生成**: 不落盘、不缓存，每次请求动态生成 WebP。图片元数据（宽高、文件大小）通过响应头返回，前端在加载缩略图时读取
4. **扫描不读元数据**: `scan_images` 只做文件名匹配，不打开图片读取尺寸，不调用 `os.stat`。选择目录的响应速度大幅提升
5. **扫描深度上限**: 选中目录为第 1 层，最多再向下 2 层子目录（合计 3 层）。目录浏览 `/api/dirs` 仅列直接子目录，不无限递归
6. **配置不缓存**: `load_config()` 每次从文件读取，修改 `config.toml` 即刻生效（无需重启）
7. **反代支持**: 根路径直接返回 `index.html`；`config.toml` 中 `path_prefix` 为预留项，当前未在代码中读取，由 Nginx 剥离前缀转发即可
8. **虚拟列表高度动态调整**: 初始用估算高度占位，加载缩略图后按原图宽高比计算真实高度，更新 DOM 和位置缓存

## 配置文件

`config.toml` 是唯一配置源（不读环境变量）：
- `server.host/port` — 监听地址。当前配置为 `127.0.0.1:60007`
- `app.path_prefix` — Nginx 反代前缀（预留，代码未读取）。当前配置值为 `/images`
- `app.allowed_root` — 限制可浏览根目录（安全边界）。当前配置为 `/mnt/f/images`；留空则不限制
- `app.thumbnail_size` — 瀑布流缩略图最长边上限。当前配置为 `1080`，实际还会按客户端展示宽度钳制
- `app.viewer_size` — 查看器预览最长边。当前配置为 `1920`
- `scan.extensions` — 支持的图片扩展名。实际生效范围为与 `.jpg` / `.jpeg` / `.png` / `.webp` 的交集

## 依赖

- `fastapi` + `uvicorn[standard]` — Web 框架与 ASGI 服务器
- `Pillow` — 缩略图生成
- `tomli` — Python <3.11 的 TOML 解析回退
- `pytest` + `httpx` — 测试依赖，见 `requirements-dev.txt`
