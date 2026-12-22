"""Read before running. This checker is only for the bundled gain example."""

from decimal import Decimal
import json
from pathlib import Path


def fail_if(condition, message):
    if condition:
        raise SystemExit(message)


data = json.loads(Path("measurements.json").read_text(encoding="utf-8"))
fail_if(data["source"] != "synthetic", "This example requires synthetic input.")
millivolts = Decimal(data["input_mV"]) * Decimal(data["gain"])
report = Path("report.txt").read_text(encoding="utf-8")
fail_if(report.splitlines() != [f"The predicted output was {millivolts:.1f} mV.",
                                 "The device was not tested on a bench."],
        "The expected prediction or the bench disclaimer changed.")
print("FACT " + json.dumps({"id": "output", "unit": "mV", "value": str(millivolts)}))
