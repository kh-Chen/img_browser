"""
图片浏览器 - 主应用入口
"""
import logging
import os
import sys

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from server.config import load_config
from server.routes.images import router as images_router
from server.routes.original import router as original_router
from server.routes.thumbnail import router as thumbnail_router

config = load_config()

app = FastAPI(title="图片浏览器", docs_url=None, redoc_url=None)
app.state.base_dir = None
app.state.random_mode = True
app.state.image_cache = None  # {directory, random_mode, seed, images}；删除留墓碑，重选时重建
app.state.select_generation = 0  # 每次选择目录递增，过期扫描不得覆盖新缓存


@app.get("/")
async def root():
    """根路径直接返回 index.html（避免重定向导致反代路径丢失）"""
    index_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "index.html")
    return FileResponse(index_path, headers={"Cache-Control": "no-cache"})


app.include_router(images_router)
app.include_router(thumbnail_router)
app.include_router(original_router)

static_dir = os.path.join(project_root, "static")
if os.path.isdir(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


def main():
    """启动服务器"""
    import uvicorn

    host = config["server"]["host"]
    port = config["server"]["port"]

    print(f"图片浏览器启动中...")
    print(f"访问地址: http://{host}:{port}")

    uvicorn.run("server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
