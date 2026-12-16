# Ivy League Reference

A personal, static stats site for Ivy League men's basketball: players, schools,
seasons, box scores, leaders, head-to-head records, AP polls and NBA draft picks.

Data: CollegeBasketballData.com API (free key). Player stats run from 2004-05 on (the API has none before that);
earlier seasons have team results, ratings and polls only. 2020-21 was canceled (COVID).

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

## Live site
https://ivyleaguereference.pages.dev (Cloudflare Pages, legacy Pages project; free).

Publish after a rebuild:
```
npx wrangler pages deploy site --project-name ivyleaguereference --branch main
```
Do not add a `wrangler.jsonc`/`wrangler.toml` here: wrangler would treat the folder as a Worker and the deploy fails.
Only `site/` is published; never upload `data/` (the API terms forbid mirroring raw data).
