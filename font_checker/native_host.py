"""Chrome native messaging: only launch/discover this app, never arbitrary commands."""
import json
import struct
import sys
from . import __version__
from .constants import EXTENSION_ORIGIN
from .runtime import ensure_service, bridge_command

MAX_MESSAGE_BYTES = 1024 * 1024


def read_exact(stream, size):
    chunks = bytearray()
    while len(chunks) < size:
        chunk = stream.read(size - len(chunks))
        if not chunk:
            raise ValueError("Native Messaging 消息不完整。")
        chunks.extend(chunk)
    return bytes(chunks)


def read_message(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) < 4:
        header += read_exact(stream, 4 - len(header))
    size = struct.unpack("=I", header)[0]
    if not 1 <= size <= MAX_MESSAGE_BYTES:
        raise ValueError("Native Messaging 消息大小不正确。")
    payload = json.loads(read_exact(stream, size))
    if not isinstance(payload, dict):
        raise ValueError("消息必须是 JSON 对象。")
    return payload


def write_message(stream, response):
    encoded = json.dumps(response, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ValueError("响应过大。")
    stream.write(struct.pack("=I", len(encoded)) + encoded)
    stream.flush()


def handle_message(message):
    operation = message.get("type")
    if operation == "ping":
        return {"ok": True, "application": "ppt-font-checker", "version": __version__}
    if operation == "connect":
        return {"ok": True, **ensure_service()}
    if operation == "mcp_config":
        command = bridge_command()
        return {"ok": True, "config": {"mcpServers": {"ppt-font-checker": {"command": command[0], "args": command[1:] + ["--mcp"]}}}}
    raise ValueError("不支持的插件操作。")


def main(origin=None):
    if origin is not None and origin.rstrip("/") != EXTENSION_ORIGIN:
        raise ValueError("此扩展未获授权。")
    if sys.platform == "win32":
        import msvcrt, os
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    incoming, outgoing = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            message = read_message(incoming)
            if message is None:
                return
            response = handle_message(message)
        except (ValueError, OSError) as error:
            write_message(outgoing, {"ok": False, "error": str(error)})
            return
        write_message(outgoing, response)
