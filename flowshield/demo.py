from decimal import Decimal

from .market import Observation

D = Decimal


def sample():
    # Synthetic inputs. Consecutive points exercise both directions, no trade and a stale gap.
    pairs = [
        ("50.50", "49.90"), ("50.24", "49.91"), ("50.07", "49.93"),
        ("49.89", "49.81"), ("49.82", "49.74"), ("49.80", "49.72"),
        ("50.13", "49.96"), None, ("49.96", "49.84"), ("49.87", "49.79"),
        ("49.51", "49.29"), ("49.57", "49.35"), ("49.63", "49.46"),
        ("50.06", "49.84"), ("50.29", "50.23"), ("50.43", "50.31"),
        ("50.52", "50.39"), ("50.23", "50.11"), ("49.92", "49.71"),
        ("50.09", "49.98"), ("50.13", "50.03"), ("49.95", "49.78"),
        ("49.78", "49.66"), ("49.69", "49.56"),
    ]
    start = 1_796_193_000_000
    for index, item in enumerate(pairs):
        stamp = start + index * 5000
        if item is None:
            yield Observation(stamp, error="STALE", raw={"source": "synthetic"})
            continue
        yield Observation(stamp, 1000 + index, f"synthetic-block-{index}", f"synthetic-state-{index}",
                          index + 1, D(625), 625 * 10**18, D("0.08"), D(item[0]), D(item[1]),
                          D("50.04"), D("49.96"), raw={"source": "synthetic"})
