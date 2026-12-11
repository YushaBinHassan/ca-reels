"""Post every reel waiting in queue/ to Instagram, then clear it.

Each reel lives in its own folder:
    queue/<reel-id>/reel.mp4      the 9:16 video
    queue/<reel-id>/caption.txt   the full caption (hook + hashtags)

For each folder this script:
  1. builds the public raw.githubusercontent.com link to reel.mp4
  2. creates an Instagram REELS container (share_to_feed=false, Reels tab only)
  3. waits until Instagram finishes processing the video
  4. publishes it and reads back the permalink
  5. writes the result to log/<reel-id>.json and deletes the queue folder

If anything fails, the folder stays in queue/, the error goes to
log/<reel-id>.json, and the job ends with a failure (GitHub emails the owner).
"""

import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/v23.0"
TOKEN = os.environ["IG_ACCESS_TOKEN"]
IG_USER_ID = os.environ["IG_USER_ID"]
REPO = os.environ["GITHUB_REPOSITORY"]  # e.g. YushaBinHassan/ca-reels
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

ROOT = pathlib.Path(__file__).resolve().parent.parent
QUEUE = ROOT / "queue"
LOG = ROOT / "log"


class GraphError(Exception):
    pass


def graph(method, path, **params):
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    if method == "GET":
        req = urllib.request.Request(f"{GRAPH}/{path}?{data.decode()}")
    else:
        req = urllib.request.Request(f"{GRAPH}/{path}", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            err = json.loads(body).get("error", {})
            msg = f"{err.get('type')} code {err.get('code')}: {err.get('message')}"
        except ValueError:
            msg = body[:300]
        raise GraphError(msg) from None


def post_one(folder: pathlib.Path) -> dict:
    mp4s = sorted(folder.glob("*.mp4"))
    video = mp4s[0] if mp4s else folder / "reel.mp4"
    caption_file = folder / "caption.txt"
    if not video.exists() or not caption_file.exists():
        raise GraphError("folder needs both reel.mp4 and caption.txt")
    caption = caption_file.read_text(encoding="utf-8").strip()
    rel = video.relative_to(ROOT).as_posix()
    video_url = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{rel}"

    container = graph(
        "POST", f"{IG_USER_ID}/media",
        media_type="REELS", video_url=video_url,
        caption=caption, share_to_feed="false",
    )["id"]
    print(f"  container {container} created, waiting for processing")

    for _ in range(60):  # up to ~10 minutes
        time.sleep(10)
        status = graph("GET", container, fields="status_code,status")
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise GraphError(f"processing {code}: {status.get('status')}")
    else:
        raise GraphError("Instagram did not finish processing within 10 minutes")

    if folder.name.startswith("test-"):
        # Test folders: prove Instagram can fetch and process the video, never publish.
        return {"test": True, "container": container, "note": "processed FINISHED, not published"}

    media_id = graph("POST", f"{IG_USER_ID}/media_publish", creation_id=container)["id"]
    info = graph("GET", media_id, fields="permalink")
    return {"media_id": media_id, "permalink": info.get("permalink")}


def main():
    LOG.mkdir(exist_ok=True)
    folders = sorted(p for p in QUEUE.glob("*") if p.is_dir()) if QUEUE.exists() else []
    if not folders:
        print("Nothing in queue/.")
        return 0
    failed = 0
    for folder in folders:
        reel_id = folder.name
        if not list(folder.glob("*.mp4")) or not (folder / "caption.txt").exists():
            print(f"Waiting on {reel_id}: needs an .mp4 and caption.txt")
            continue
        print(f"Posting {reel_id}")
        record = {"reel_id": reel_id, "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            record.update(status="posted", **post_one(folder))
            for f in folder.iterdir():
                f.unlink()
            folder.rmdir()
            print(f"  done: {record.get('permalink') or record.get('note')}")
        except Exception as e:  # keep the folder so it can be retried
            failed += 1
            record.update(status="failed", error=str(e))
            print(f"  FAILED: {e}")
        (LOG / f"{reel_id}.json").write_text(json.dumps(record, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
