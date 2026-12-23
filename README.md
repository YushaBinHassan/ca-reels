# ca-reels

CurrentAffairs reel hosting and auto-posting to Instagram (@currentaffairs.ig).

## How it works

1. A reel is added as `queue/<reel-id>/reel.mp4` plus `queue/<reel-id>/caption.txt`.
2. The push starts the **Post reels to Instagram** workflow on GitHub's servers.
3. The workflow gives Instagram the public link to the video, waits for processing,
   and publishes it as a Reel (Reels tab only, not the profile grid).
4. The result (post link or error) is saved in `log/<reel-id>.json`, and the video
   is deleted from `queue/` once it is live.

If a reel fails, it stays in `queue/`, the error is in `log/`, and GitHub emails the
account owner. Re-run the workflow from the Actions tab to retry.

## Secrets (Settings → Secrets and variables → Actions)

- `IG_ACCESS_TOKEN`: Meta system user token with `instagram_content_publish`
- `IG_USER_ID`: Instagram business account ID

No PC needs to be on: everything runs on GitHub.

## Website articles (currentaffair247.com)

Pushing `articles/<id>/article.json` starts the **Publish website articles** workflow.
It uploads the photo, saves the article and SEO fields in WordPress, and writes the
result to `articles-log/<id>.json`. Format: see `scripts/post_article.py`.

Secrets: `WP_USER` (WordPress username) and `WP_APP_PASSWORD` (WordPress Application Password).
