# Smoke-aware evacuation: V12 Panda3D viewer and presentation videos

## Browser replay viewer

Open the [GitHub Pages viewer](https://ruler1208.github.io/Fire-escape-ML/) to compare the four agents, scrub the recorded scenarios, and review held-out results. The browser uses a 2D map. The Panda3D viewer below provides the 3D presentation, Story Mode, and video export.

The Pages site serves `/docs` from `main`. To develop locally, run `python3 -m http.server 3000 --directory docs` from the repository root. If you regenerate the recordings, copy `data/replays.json` and `data/results_v12.json` into `docs/data/` before publishing.

## Panda3D desktop viewer

A Python-only desktop app (Panda3D, orthographic isometric camera) for the BMDS2114 presentation. It replays
the recorded held-out episodes from `Smoke_Aware_Evacuation_Master V12.ipynb` and renders two 1080p videos
from one verified record. It does not use a browser, HTML, JavaScript, Jupyter, models or retraining.

```
run_viewer.py               interactive viewer / Story Mode / screenshots
export_replays.py           V12 notebook (+ demo .html) -> data/replays.json and data/results_v12.json
tools/make_story_record.py  verification gate -> data/story_record.json (the one record behind both videos)
tools/build_videos.py       renders the picture once -> NoVoice + Narrated MP4s, subtitles, narrator sheet
tools/verify.py             data, chart values, record, UI demo, story timing and the two MP4s
story/script_v12.json       caption / narration script (DRAFT until the team approves it)
evacviewer/                 app source (scene, ui, evidence, charts, record, script, story, audio, export)
```

## Source of the video episode

The episode is V12's **Map 1 · P5 Combined · Part B (after tuning)**. It is read from
`results/Smoke_Aware_master_standard_outputs.zip → animations/Successful_evacuation_demo_PartB.html` in
`Smoke_Aware_Evacuation_Package_V11.zip`. That package's master notebook is byte-identical to
`Smoke_Aware_Evacuation_Master V12.ipynb` (same SHA-256), and its outputs come from the same run: its
before/after players and CSV tables equal the V12 notebook's. The selected episode is **test scenario #103**,
training seed 11, with all four recorded as Escaped.

The ordinary full-evaluation player uses test scenario #100, where tuned PPO is caught by fire at tick 24. The
gate (`tools/make_story_record.py`) refuses that player. To rebuild the data:

```bash
python export_replays.py "Smoke_Aware_Evacuation_Master V12.ipynb" --demo-html Successful_evacuation_demo_PartB.html
python tools/make_story_record.py
python tools/build_videos.py --script-only
```

## Setup

```bash
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run_viewer.py
```

## Using the UI in the presentation

- **Scenario browser** tabs: *Part A* (before tuning), *Part B* (after), *B · demo* (selected: every method
  escapes). Every chip shows the genuine outcome: E = Escaped, F = Caught by fire, T/O = Timed out, with ticks.
- **Agents**: SARSA, RSARSA-inspired, DDQN, PPO or All four, on one shared tick clock. The status cards show tick,
  cell, action, exposure and outcome.
- **More metrics** (`M`) lists steps, reward, invalid moves, revisits, smoke ticks, exposure and exit reached, each
  shown at the current tick with the final value in brackets.
- **Timeline**: Play/Pause, Restart, step, scrub and ½× to 4× speed. Marks show the corridor closure (purple) and each
  agent's terminal tick. From the closure tick the closed cell pulses and carries a label.
- **Evidence** (`V`), for Q&A, has five pages:
  - Escape rate: the before/after chart with its denominator.
  - Failures: fire, timeout, exposure, invalid moves and revisits per phase.
  - Ensembles (8.2).
  - Tuning (7.2–7.4, 8.3).
  - Limitations.

  Each page names its notebook section and cell.

Rubric walkthrough:
1. Problem: Story Mode opening, or the legend on any scenario.
2. System: switch methods on B · demo, replay the closure, scrub back.
3. Metrics: More metrics, then Evidence → Failures.
4. Tuning and ensembles: Evidence → Escape rate / Tuning / Ensembles.
5. Failures and limitations: the Part B tab (red F chips) and Evidence → Limitations.

## The film (Story Mode = the videos)

The sections run in this order:
1. Fictional opening: Malaya in the 1940s, sirens, a distant flash, then fire inside the block.
2. The project question.
3. The shared start, labelled exits and a hazard legend.
4. The four agents.
5. **"Selected held-out demonstration · M1 Combined · Part B"**, replayed on a shared clock and paused at the
   corridor closure. The pause highlights the closed cell and every agent's position.
6. **Scene A**: recorded outcome, arrival tick, exit reached and exposure, plus one observation computed from the frames.
7. **Scene B**: before/after chart of the overall held-out escape rate.
8. Three team cards: tuning, ensemble finding, limitation.
9. **"Fictional epilogue · The simulation ends at the exit"**, then a quiet, non-graphic ending and an end card
   restating that all four escaped and that the notebook has no medical model.

All numbers in captions come from `story_record.json` and `results_v12.json`. Captions never say an agent
"rerouted": V12 decides that by re-running the policy without the closure, so the frames alone cannot support it.

### Narration and the two videos

1. The team edits and approves `story/script_v12.json`. `--script-only` writes the filled-in narrator sheet.
2. A team member records each line as its own WAV file, `narration/L01.wav` … `L27.wav`, reading word for word.
3. Run `python tools/build_videos.py --voice-dir narration`. This:
   - lets each recording set its line's timing;
   - renders the picture **once**;
   - writes `M1_Combined_PartB_NoVoice_1080p.mp4` (music + effects) and `M1_Combined_PartB_Narrated_1080p.mp4`
     (the same video stream, music ducked under the voice);
   - writes `M1_Combined_PartB_subtitles_en.srt` and a timing file.
4. Run `python tools/verify.py --notebook ... --demo-html ... --videos videos`. It checks 1920×1080 at 30 fps, equal
   durations, identical video streams, audio in both files, and that the narrated file is louder where the narrator speaks.

Without `--voice-dir`, only the NoVoice video and draft subtitles are produced. The tool never synthesises a voice.

`python run_viewer.py --story` plays the same film live. If `narration/` exists, it plays the recorded lines as well.

## OBS (optional live capture)

Base and output resolution 1920×1080 at 30 fps. Add a Window Capture of "Smoke-aware evacuation replays (Panda3D)",
then run `python run_viewer.py --story --size 1920x1080 --story-delay 4`.
