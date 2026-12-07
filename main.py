import modal
import subprocess
import os
import base64

INSTALL_SCRIPT_VERSION = 2

# Optional deploy-time settings (read when `modal deploy` loads this file):
#   MODAL_REGION            Comma-separated region ids (e.g. "us-east" or "ap-northeast-1,eu-west-1").
#                           Unset or empty = Modal default scheduling (no fixed region).
#                           See https://modal.com/docs/guide/region-selection
#   MODAL_NONPREEMPTIBLE    Set to the string "true" to enable nonpreemptible on the Function; omit or "false" otherwise.
def _modal_function_options():
    """Build optional kwargs for @app.function from environment (CI / local deploy)."""
    opts = {}
    raw_region = os.environ.get("MODAL_REGION", "").strip()
    if raw_region:
        parts = [p.strip() for p in raw_region.split(",") if p.strip()]
        if parts:
            opts["region"] = parts
    if os.environ.get("MODAL_NONPREEMPTIBLE", "").strip() == "true":
        opts["nonpreemptible"] = True
    return opts

app = modal.App("zero")
vevc_image = (
    modal.Image.debian_slim()
        .apt_install("curl", "unzip", "supervisor", "procps")
        .run_commands(
            # TODO: 将下方 URL 替换为你自己的 GitHub 仓库地址
            f'curl -fsSL "https://raw.githubusercontent.com/yin753/modal-zero/main/install.sh?v={INSTALL_SCRIPT_VERSION}" | bash'
        )
        .pip_install("fastapi[standard]")
)

_supervisor_started = False

def start_supervisor():
    global _supervisor_started
    if not _supervisor_started:
        os.environ["ENABLE_SC"] = "true" if "E" in os.environ else "false"
        subprocess.run(["supervisord"], env=os.environ.copy())
        _supervisor_started = True

@app.function(
    image=vevc_image,
    secrets=[modal.Secret.from_name("zero")],
    min_containers=1,
    max_containers=1,
    scaledown_window=1200,
    **_modal_function_options(),
)
@modal.asgi_app()
def main():
    from fastapi import FastAPI
    from fastapi.responses import PlainTextResponse

    start_supervisor()
    web_app = FastAPI()
    uuid = os.environ["U"]

    @web_app.get("/status", response_class=PlainTextResponse)
    async def status():
        start_supervisor()
        return "UP"

    @web_app.get(f"/{uuid}", response_class=PlainTextResponse)
    async def sub():
        import urllib.request
        import urllib.parse

        start_supervisor()
        domain = os.environ["D"]

        # 保留原直连节点，防止外部列表拉取失败时订阅为空
        nodes = [(domain, "443", "modal-de-argo")]

        ip_list_url = "https://bestcf.tools12345.com/wetest/ipv4.txt"
        try:
            req = urllib.request.Request(ip_list_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                lines = resp.read().decode("utf-8", errors="ignore").splitlines()

            for idx, line in enumerate(lines, start=1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                # 兼容 IP、IP:端口、IP#备注、IP:端口#备注 四种格式
                if "#" in line:
                    addr_part, remark = line.split("#", 1)
                    name = f"modal-de-{remark.strip()}" if remark.strip() else f"modal-de-优选{idx}"
                else:
                    addr_part = line
                    name = f"modal-de-优选{idx}"

                if ":" in addr_part:
                    ip, port = addr_part.rsplit(":", 1)
                else:
                    ip, port = addr_part, "443"

                nodes.append((ip.strip(), port.strip(), name))
        except Exception:
            # 拉取超时或失败时自动回退，仅返回基础直连节点
            pass

        sub_urls = [
            f"vless://{uuid}@{addr}:{port}?encryption=none&security=tls&sni={domain}&fp=chrome&insecure=0&allowInsecure=0&type=ws&host={domain}&path=%2F%3Fed%3D2560#{urllib.parse.quote(name)}"
            for addr, port, name in nodes
        ]
        return base64.b64encode("\n".join(sub_urls).encode("utf-8")).decode("utf-8")

    return web_app
