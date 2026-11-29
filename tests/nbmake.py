"""Notebooks made in tests, with invented data: as Jupyter, VS Code and others write them. No real notebooks."""

import base64
import json

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 40).decode()


def code(src, outputs=(), count=None, cid=None, **extra):
    cell = {"cell_type": "code", "execution_count": count, "metadata": {}, "outputs": list(outputs), "source": src,
            **extra}
    if cid:
        cell["id"] = cid
    return cell


def md(src, cid=None, **extra):
    cell = {"cell_type": "markdown", "metadata": {}, "source": src, **extra}
    if cid:
        cell["id"] = cid
    return cell


def nb_text(cells, indent=1, minor=5, crlf=False, final_newline=True, sort_keys=True, kernel="python3", **top):
    """A notebook as a tool writes it: Jupyter (indent 1, keys sorted, a final newline), VS Code and others vary."""
    doc = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python",
                                                       "name": kernel},
                                        "language_info": {"name": "python"}},
           "nbformat": 4, "nbformat_minor": minor, **top}
    text = json.dumps(doc, indent=indent, sort_keys=sort_keys, ensure_ascii=False)
    if final_newline:
        text += "\n"
    return text.replace("\n", "\r\n") if crlf else text


SAMPLE = [
    md(["# Sales\n", "Totals by région — £\n"], cid="m1"),
    code(["df = load('sales.csv')\n", "df.describe()"], count=7, cid="c1", outputs=[
        {"output_type": "stream", "name": "stdout", "text": ["loaded 12 rows\n"]},
        {"output_type": "execute_result", "execution_count": 7, "metadata": {},
         "data": {"text/plain": ["   a  b\n", "0  1  2"], "text/html": ["<table><tr><td>1</td></tr></table>"]}},
    ]),
    code("plot(df)", count=8, cid="c2", outputs=[
        {"output_type": "display_data", "metadata": {}, "data": {"image/png": PNG, "text/plain": ["<Figure>"]}}]),
    code("df['region']", count=9, cid="c3", outputs=[
        {"output_type": "error", "ename": "KeyError", "evalue": "'region'",
         "traceback": ["\x1b[0;31mKeyError\x1b[0m Traceback", "\x1b[0;32mline 1\x1b[0m"]}]),
    code("w", count=None, cid="c4", outputs=[
        {"output_type": "display_data", "metadata": {},
         "data": {"application/vnd.jupyter.widget-view+json": {"model_id": "x"},
                  "text/plain": ["IntSlider(value=3)"]}}]),
]


def png(width=40, height=30, rgb=(200, 60, 40)):
    """A real PNG of one colour (invented pixels), as a chart's output would be saved: base64."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\0" + bytes(rgb) * width for _ in range(height))
    raw = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return base64.b64encode(raw).decode()
