"""Post today's Purified Words reel to Instagram (@purifiedwords) at 8:00 PM New York time.

Separate from post_reel.py: uses only purifiedwords/. No Claude session or PC needed.
    purifiedwords/schedule.json   [{date, video, caption}]  one entry per New York date
    purifiedwords/videos/         the 9:16 MP4 files
    purifiedwords/log/<date>.json result: ready -> posted, or failed

  post_purifiedwords.py prepare   upload the video to Instagram (unpublished)
  post_purifiedwords.py publish   wait until 8:00 PM, check for duplicates, publish
"""
import datetime as dt, json, os, pathlib, sys, time
from zoneinfo import ZoneInfo

os.environ["IG_USER_ID"] = IG = "17841448224952422"  # @purifiedwords only
from post_reel import GraphError, graph, REPO, BRANCH

ROOT = pathlib.Path(__file__).resolve().parent.parent / "purifiedwords"
NY = ZoneInfo("America/New_York")
now = lambda: dt.datetime.now(NY)


def main(step):
    today = now().date().isoformat()
    item = next((x for x in json.loads((ROOT / "schedule.json").read_text("utf-8")) if x["date"] == today), None)
    if not item:
        print("Nothing scheduled for", today); return 0
    log = ROOT / "log" / f"{today}.json"
    log.parent.mkdir(exist_ok=True)
    rec = json.loads(log.read_text()) if log.exists() else {"date": today, "video": item["video"]}
    if rec.get("status") == "posted":
        print("Already posted"); return 0
    save = lambda **k: (rec.update(k, time_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), log.write_text(json.dumps(rec, indent=2) + "\n"))
    try:
        if step == "prepare":
            if rec.get("status") == "ready" and rec.get("ai_label"):
                return 0
            cid = graph("POST", f"{IG}/media", media_type="REELS", caption=item["caption"], share_to_feed="true", thumb_offset="700", is_ai_generated="true",
                        video_url=f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/purifiedwords/videos/{item['video']}")["id"]
            for _ in range(60):
                time.sleep(10)
                s = graph("GET", cid, fields="status_code,status")
                if s.get("status_code") == "FINISHED":
                    break
                if s.get("status_code") in ("ERROR", "EXPIRED"):
                    raise GraphError(f"processing {s}")
            else:
                raise GraphError("processing took over 10 minutes")
            rec.pop("error", None); save(status="ready", container=cid, ai_label=True)
        else:
            if rec.get("status") != "ready":
                raise GraphError(rec.get("error", "video was not prepared"))
            at = now().replace(hour=20, minute=0, second=0, microsecond=0)
            while now() < at:
                time.sleep(min(60, max(1, (at - now()).total_seconds())))
            for m in graph("GET", f"{IG}/media", fields="caption,permalink", limit="25").get("data", []):
                if (m.get("caption") or "").strip() == item["caption"].strip():
                    save(status="posted", media_id=m["id"], permalink=m.get("permalink"), note="was already live"); return 0
            mid = graph("POST", f"{IG}/media_publish", creation_id=rec["container"])["id"]
            save(status="posted", media_id=mid)
            save(permalink=graph("GET", mid, fields="permalink").get("permalink"))
        print(step, "ok"); return 0
    except Exception as e:
        if rec.get("status") != "posted":
            save(status="failed", error=str(e))
        print("FAILED:", e); return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
