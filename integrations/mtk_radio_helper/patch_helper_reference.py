# SPDX-License-Identifier: GPL-2.0-only
"""Pinned bench-only acquisition overlay. Keeps upstream default callers unchanged."""
from pathlib import Path
import sys

REPLACEMENTS = [
  [
    "    void TakeCard()\n    {\n        var card = Card.Find() ?? throw new InvalidOperationException(",
    "    void TakeCard(Card.Info? pugnExpected = null)\n    {\n        var card = Card.Find(pugnExpected?.InstanceId) ?? throw new InvalidOperationException("
  ],
  [
    "        _takenCard = card;\n        if (Card.PendingBind(card.HardwareId) is not null)",
    "        if (pugnExpected is not null && (!string.Equals(card.InstanceId,pugnExpected.InstanceId,StringComparison.OrdinalIgnoreCase) ||\n            !string.Equals(card.InfPath,pugnExpected.InfPath,StringComparison.OrdinalIgnoreCase) ||\n            !string.Equals(card.Provider,pugnExpected.Provider,StringComparison.OrdinalIgnoreCase) ||\n            !Card.VendorDriverStarted(card,pugnExpected.InstanceId,pugnExpected.InfPath)))\n            throw new InvalidOperationException(\"Bench driver identity changed before acquisition\");\n        _takenCard = card;\n        if (Card.PendingBind(card.HardwareId) is not null)"
  ],
  [
    "            Say(\"taking the card failed: \" + e.Message);\n            EnsureVendorDriver();",
    "            Say(\"taking the card failed: \" + e.Message);\n            if (pugnExpected is null) EnsureVendorDriver();"
  ],
  [
    "        Say(\"the register proxy did not start: \" + state);\n        EnsureVendorDriver();",
    "        Say(\"the register proxy did not start: \" + state);\n        if (pugnExpected is null) EnsureVendorDriver();"
  ],
  [
    "            _ = Task.Run(() => WlanWake.Save(Say, card.InstanceId));",
    "            if (pugnExpected is null) _ = Task.Run(() => WlanWake.Save(Say, card.InstanceId));\n            else WlanWake.Save(Say, card.InstanceId);"
  ]
]

def patch(source):
    for old,new in REPLACEMENTS:
        if source.count(old)!=1:
            raise ValueError("Pinned helper anchor missing or non-unique: "+old[:80])
        source=source.replace(old,new,1)
    return source

if __name__=="__main__":
    target=Path(sys.argv[1])
    target.write_text(patch(target.read_text(encoding="utf-8")),encoding="utf-8")
