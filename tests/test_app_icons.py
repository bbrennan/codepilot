"""The app window's icon. Chrome draws an installed app's Dock and taskbar tile from the web-app manifest's raster icons;
with only an SVG and a 64 px PNG, one Mac showed a blank white tile. The manifest lists 192 and 512 px PNGs, served."""

import json
import struct
from pathlib import Path

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient

from codepilot.agent import Agent
from codepilot.server import create_app

STATIC = Path(__file__).resolve().parent.parent / "codepilot" / "static"


def png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    return struct.unpack(">II", data[16:24])


@pytest.mark.parametrize("size", [192, 512])
def test_the_manifest_lists_a_png_icon_of_each_size_chrome_wants(cfg, store, size):
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    manifest = json.loads(client.get("/static/manifest.webmanifest").text)
    icon = next((i for i in manifest["icons"] if i.get("sizes") == f"{size}x{size}" and i["type"] == "image/png"), None)
    assert icon is not None, manifest["icons"]
    r = client.get(icon["src"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert png_size(r.content) == (size, size)
    assert icon.get("purpose", "any") == "any"
