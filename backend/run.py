import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn

from app.config import HOST, PORT


def local_ips():
    ips = set()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None):
            ip = info[4][0]
            if ip.count(".") == 3 and not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


if __name__ == "__main__":
    print("=" * 60)
    print("市场部项目信息管理系统")
    print(f"本机访问：http://127.0.0.1:{PORT}")
    for ip in local_ips():
        print(f"局域网访问：http://{ip}:{PORT}")
    print("默认管理员：admin / Admin@123456（首次登录需修改密码）")
    print("=" * 60)
    uvicorn.run("app.main:app", host=HOST, port=PORT, workers=1, log_level="info")
