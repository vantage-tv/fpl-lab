# Crowd check (research only)

Each data run before a deadline saves a slim snapshot of CrowdFPL's creator calls (captain, transfers in and out,
hold, avoid: player ids and support counts only) beside FPL Lab's own numbers at the same moment
(`gwN.json`). Once points are in, `engine/crowd_watch.py` scores both and writes `report.md`.

Nothing here is shown on the site. The aim is to see whether creator opinion carries information the model
misses; if it doesn't, there's nothing to add. Review after four to six gameweeks.
