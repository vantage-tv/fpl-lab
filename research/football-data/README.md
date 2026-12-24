# football-data.co.uk: what we keep and how often we ask

The site's owner allows private use and "at most light (twice per week maximum) automated download", so the whole project
downloads on at most two occasions in any seven days. `engine/football_data.py` is the only code that does it, and only
from GitHub Actions on the main branch.

- `log.json` counts the occasions. Each one is written here, and accepted by GitHub, before anything is downloaded.
  **Don't delete or reset it.** If it goes missing, downloads stop until it's put back from the git history.
- `derived.json` holds what the engine needs: each match's referee, cards and fouls, and the goals and result chances the
  odds implied. No raw files and no prices, because this repository is public.

To stop the downloads altogether, set `not_before` in `log.json` to a date far ahead.
