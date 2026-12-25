# Gift machine application

The Python code behind the gift machine. It has two parts: a click handler that gives a visitor a gift, and a gift wall updater that records the gift in the main README.

## Files

| File | What it does |
| --- | --- |
| `click_handler.py` | Handles a click on `/gift`: allows one gift per visitor per minute, picks a gift, sends a `repository_dispatch` event to GitHub and shows the visitor a gift page. Entry point: `app.click_handler.lambda_handler` (AWS Lambda function URL, Python 3.12). |
| `templates/gift_page.html` | The page a visitor sees after clicking. |
| `wall.py` | Gift wall updater. Adds the gift to `data/stats.json` and rewrites the gift wall in the main `README.md`. Run with `python -m app.wall`. |
| `gifts.py` | Loads the gift list and picks a gift. Used by both parts. |
| `../config/gifts.yaml` | The gift list: id, name, image and message of each gift, plus how many rows the wall shows. |

## Click handler settings

Set as environment variables:

| Variable | Meaning |
| --- | --- |
| `GITHUB_REPO` | `owner/name` of the repository |
| `BRANCH` | Branch the README lives on (default `main`) |
| `THROTTLE_TABLE` | DynamoDB table: partition key `pk` (string), TTL attribute `expires_at` (number) |
| `TOKEN_PARAMETER` | Name of an SSM Parameter Store SecureString holding a fine-grained GitHub token |
| `THROTTLE_SECONDS` | Seconds between gifts per visitor (default 60) |
| `IP_HASH_SALT` | Visitor IPs are hashed with this; raw IPs are never stored |

Responses: `200` gift page, `429` same visitor too soon, `502` GitHub refused the dispatch, `405` not a GET request. Any path other than `/gift` redirects to the repository.

## Gift wall updater

Inputs (environment variables): `GIFT_ID`, the gift sent by the click handler, and `RUN_ID`, used to pick a gift if the id is unknown.

The main `README.md` must contain these two lines. The updater replaces everything between them:

```
<!-- GIFT-WALL:START -->
<!-- GIFT-WALL:END -->
```

To Run it locally:

```
pip install -r requirements.txt
GIFT_ID=star RUN_ID=1 python -m app.wall
```

On Windows PowerShell: `$env:GIFT_ID="star"; $env:RUN_ID="1"; python -m app.wall`
