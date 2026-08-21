import asyncio
import json
import logging

log = logging.getLogger(__name__)


async def probe_rtsp(url: str, timeout: float = 10.0) -> dict | None:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-rtsp_transport", "tcp",
        "-timeout", str(int(timeout * 1_000_000)),
        url,
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout + 2)
        if proc.returncode == 0:
            return json.loads(stdout)
    except (TimeoutError, Exception) as e:
        log.debug("rtsp_probe failed for %s: %s", url, e)
    return None


async def is_rtsp_reachable(url: str, timeout: float = 10.0) -> bool:
    result = await probe_rtsp(url, timeout)
    return result is not None
