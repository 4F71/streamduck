"""Local Docker containers, read-only."""

import aiohttp

SOCKET = "/var/run/docker.sock"
URL = "http://docker/containers/json?all=1"
TIMEOUT = aiohttp.ClientTimeout(total=3)


def _port(port: dict) -> str:
    """`8080→80`, or just the container port if it is not published."""
    inner = str(port.get("PrivatePort", "?"))
    if port.get("Type") != "tcp":
        inner += f"/{port.get('Type', '?')}"
    return f"{port['PublicPort']}→{inner}" if port.get("PublicPort") else inner


def _container(item: dict) -> dict:
    names = item.get("Names") or [item.get("Id", "")[:12]]
    # The same port is listed twice, for IPv4 and IPv6.
    ports = sorted({_port(port) for port in item.get("Ports") or []})
    return {
        "name": names[0].removeprefix("/"),
        "status": item.get("Status", ""),
        "ports": ", ".join(ports),
    }


def summarize(containers: list[dict]) -> dict:
    """List running containers only, like `docker ps`; the total includes stopped ones."""
    running = [_container(item) for item in containers if item.get("State") == "running"]
    return {
        "running": len(running),
        "total": len(containers),
        "containers": sorted(running, key=lambda item: item["name"]),
    }


async def read_docker() -> dict | None:
    connector = aiohttp.UnixConnector(SOCKET)
    try:
        async with (
            aiohttp.ClientSession(connector=connector, timeout=TIMEOUT) as session,
            session.get(URL) as response,
        ):
            containers = await response.json() if response.status == 200 else None
    except aiohttp.ClientError, TimeoutError, ValueError:
        return None
    return summarize(containers) if isinstance(containers, list) else None
