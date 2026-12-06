#!/usr/bin/env python3
"""
Create data/story_record.json - the one verified record behind Story Mode and both videos.

    python tools/make_story_record.py                      # Map 1 · P5 Combined · Part B demo
    python tools/make_story_record.py --case 0::combined --collection PartB-demo

Fails (exit code 2, no file written) unless every gate check passes. See evacviewer/record.py.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evacviewer.record import RecordError, gate, make_record  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "replays.json"))
    ap.add_argument("--out", default=str(ROOT / "data" / "story_record.json"))
    ap.add_argument("--case", default="0::combined")
    ap.add_argument("--collection", default="PartB-demo")
    a = ap.parse_args()
    doc = json.loads(Path(a.data).read_text(encoding="utf-8"))
    _, checks, problems = gate(doc, a.case, a.collection)
    for c in checks:
        print(("  PASS  " if c["passed"] else "  FAIL  ") + c["check"])
    try:
        rec = make_record(doc, a.case, a.collection)
    except RecordError as e:
        print("\n" + str(e))
        if a.collection == "PartB-demo" and a.collection not in doc.get("collections", {}):
            print("\nMissing file: Successful_evacuation_demo_PartB.html (written by section 10 of the V12 notebook, also inside\n"
                  "the section 11 outputs ZIP under html/). Re-run the exporter with --demo-html <that file>, or regenerate it\n"
                  "with demo_players(partB, RUN_METHODS) using the same V12 trained agents.")
        sys.exit(2)
    Path(a.out).write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {a.out}: {rec['label']} · test scenario #{rec['scenario_index']} · seed {rec['training_seed']}")
    for m, t in rec["terminal"].items():
        print(f"  {m:16s} {t['outcome']} at tick {t['tick']}  exit {rec['exit_names'][str(t['cell'][0] * 20 + t['cell'][1])]}"
              f"  exposure {t['exposure']:g}")
    print("Observations (computed from frames):")
    for o in rec["observations"]:
        print("  -", o["id"], ":", o["text"])


if __name__ == "__main__":
    main()
