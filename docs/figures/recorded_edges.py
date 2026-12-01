# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib==3.10.8"]
# ///
"""Render the README figure with: uv run docs/figures/recorded_edges.py"""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator


ROOT = Path(__file__).resolve().parents[2]
CAPTURE = ROOT / "config/v3-demo.jsonl"
manifest = json.loads(CAPTURE.with_suffix(".jsonl.manifest.json").read_text())
data = CAPTURE.read_bytes()
if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
    raise ValueError("Recording does not match its manifest")
frames = [json.loads(line) for line in data.splitlines()]
started_ms = manifest["started_ms"]
# Default v0.3 paper costs for a DEX sell followed by a CEX buy.
slip, taker, gas, reserve = map(Decimal, ("0.0005", "0.0012", "0.01", "0.05"))

fig, ax = plt.subplots(figsize=(10, 4.4), layout=None)
fig.subplots_adjust(left=.09, right=.97, top=.71, bottom=.20)
fig.text(.045, .88, "When does a spread qualify?", fontsize=23, weight="bold", color="#172128")
fig.text(.046, .795, "HSKSwap sell / HashKey Global buy   |   Fixed 100 USDT control", fontsize=12, color="#424e57")
ax.axhline(30, color="#69747e", ls=(0, (4, 4)), lw=1.1)
ax.annotate("30 bps entry floor", (1, 30), xycoords=("axes fraction", "data"),
            xytext=(0, 6), textcoords="offset points", ha="right", fontsize=10, color="#424e57")
for asset, color, marker in (("BTC", "#16526c", "o"), ("ETH", "#9a5627", "s")):
    times, edges, rejected = [], [], []
    for row in (r for r in frames if r["asset"] == asset):
        time = (row["recorded_ms"] - started_ms) / 1000
        times.append(time)
        quote = next((q for q in row.get("quotes", []) if int(q["notional"]) == 100), None)
        if row.get("error") or not quote:
            edges.append(float("nan"))
            rejected.append(time)
            continue
        cost = Decimal(quote["cex_buy"]) * (1 + slip) * (1 + taker)
        receipt = Decimal(quote["dex_sell"]) * (1 - slip)
        edges.append(float((receipt - cost - gas - reserve) * 10000 / cost))
    ax.plot(times, edges, lw=1.3, color=color, marker=marker, ms=5.8, label=asset)
    if rejected:
        # Put unavailable reads on the axis baseline; they have no numerical edge.
        ax.scatter(rejected, [0] * len(rejected), transform=ax.get_xaxis_transform(),
                   clip_on=False, color=color, marker="x", label=f"{asset} unavailable", zorder=5)
ax.set(xlabel="Seconds from capture start", ylabel="Net edge (bps)", ylim=(0, 108), xlim=(0, 35))
ax.xaxis.set_major_locator(MultipleLocator(5))
ax.yaxis.set_major_locator(MultipleLocator(25))
ax.spines[["top", "right"]].set_visible(False)
ax.spines[["left", "bottom"]].set_color("#b8bec3")
ax.tick_params(colors="#424e57")
ax.grid(axis="y", alpha=.15)
ax.set_axisbelow(True)
ax.legend(loc="center left", bbox_to_anchor=(0,.6), ncol=3, frameon=False, fontsize=9)
fig.text(.046,.04,"Each point is a same-quantity executable quote. An entry also needs inventory, a fresh recheck and a hedge.",
         fontsize=9.5,color="#424e57")
fig.savefig(ROOT / "frontend/public/docs-media/recorded-edges.png", dpi=160)
