"""An allowlisting HTTPS proxy: the only way out of an agent container.

Agent containers sit on a network with no route to the internet. This proxy is the
one host they can reach, and it opens a tunnel only to the hosts named on its command
line, which are the model endpoints. It never sees inside the TLS stream; it decides
on the host name in the CONNECT request and resolves that name itself, so a client
cannot point an allowed name at another address.

Standard library only, because it runs alone in a small container:

    python proxy.py --port 3128 api.anthropic.com:443

Each request is logged to stdout as one JSON line.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time


def log(**fields) -> None:
    try:
        print(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}), flush=True)
    except OSError:
        # Whatever was reading this log is gone, as when the daemon that started the
        # proxy is killed with everything it started. The tunnel matters more than the line.
        pass


async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def refuse(writer: asyncio.StreamWriter, status: str) -> None:
    writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
    try:
        await writer.drain()
    except (ConnectionError, OSError):
        pass
    writer.close()


async def serve_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                       allowed: frozenset[str]) -> None:
    try:
        request = await asyncio.wait_for(reader.readline(), 15)
        while (await asyncio.wait_for(reader.readline(), 15)) not in (b"\r\n", b"\n", b""):
            pass
    except (TimeoutError, ConnectionError, OSError, ValueError):
        writer.close()
        return
    parts = request.decode("latin-1").split()
    if len(parts) != 3 or parts[0].upper() != "CONNECT":
        # Plain HTTP would let the client name any host in a header; tunnels only.
        log(target=parts[1][:200] if len(parts) > 1 else "", allowed=False, why="not CONNECT")
        await refuse(writer, "405 Method Not Allowed")
        return
    target = parts[1].lower()
    host, _, port = target.rpartition(":")
    if target not in allowed or not port.isdigit():
        log(target=target[:200], allowed=False)
        await refuse(writer, "403 Forbidden")
        return
    try:
        up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 20)
    except (TimeoutError, OSError) as err:
        log(target=target, allowed=True, error=str(err)[:200])
        await refuse(writer, "502 Bad Gateway")
        return
    log(target=target, allowed=True)
    writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
    await writer.drain()
    await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("allowed", nargs="+", help="host:port pairs a tunnel may reach")
    args = parser.parse_args()
    allowed = frozenset(item.lower() for item in args.allowed)
    server = await asyncio.start_server(lambda r, w: serve_client(r, w, allowed),
                                        "0.0.0.0", args.port)
    log(listening=args.port, allowed=sorted(allowed))
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
