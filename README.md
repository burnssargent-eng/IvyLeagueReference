# Ivy League Reference

A personal, static stats site for Ivy League men's basketball: players, schools,
seasons, box scores, leaders, head-to-head records, AP polls and NBA draft picks.

Data: CollegeBasketballData.com API (free key). Player box scores run from 2002-03 on;
earlier seasons have team results, ratings and polls only.

## Setup
1. Get a free key at https://collegebasketballdata.com/key
2. Save it in `.env` in this folder: `CBBD_API_KEY=yourkey` (git ignores `.env`)

## Pipeline
```
python3 -m ivyref.fetch --seasons 2025 --plan   # show calls needed + quota, no calls made
python3 -m ivyref.fetch --seasons 2025          # download (cached in data/raw/, never re-fetched)
python3 -m ivyref.db                            # raw JSON -> data/ivyref.db (SQLite)
python3 -m ivyref.build                         # SQLite -> site/
python3 -m http.server 8000 --directory site    # preview at http://localhost:8000
```
Full backfill: `--seasons 2003-2027`, then `--seasons 1949-2002 --history`.
In-progress season: add `--refresh`.
Free tier is 1,000 calls/month; a full modern season costs about 12 calls.
