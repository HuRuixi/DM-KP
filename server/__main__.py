"""命令行启动入口：python -m server。"""

import uvicorn


def main() -> None:
    """在本地 127.0.0.1:8765 启动 FastAPI 服务。"""
    uvicorn.run("server.app:app", host="127.0.0.1", port=8765, reload=False)


if __name__ == "__main__":
    main()
