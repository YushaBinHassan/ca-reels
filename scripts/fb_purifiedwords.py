"""Schedule Purified Words Facebook Reels (8:00 PM New York) with the AI label on.

Only the Purified Words Page. Dates come from purifiedwords/fb_run.txt, one per line.
Never publishes right away and never deletes. Results: purifiedwords/log/fb_ai.json
"""
import datetime as dt, json, os, pathlib, sys, time, urllib.error, urllib.request
from zoneinfo import ZoneInfo

os.environ["IG_USER_ID"] = "unused"
import post_reel as pr

PAGE = "201999183236263"  # Purified Words only
ROOT = pathlib.Path(__file__).resolve().parent.parent / "purifiedwords"
LOG = ROOT / "log" / "fb_ai.json"
LOG.parent.mkdir(exist_ok=True)

done = json.loads(LOG.read_text()) if LOG.exists() else {}
items = {x["date"]: x for x in json.loads((ROOT / "schedule.json").read_text("utf-8"))}
save = lambda: LOG.write_text(json.dumps(done, indent=2) + "\n")
pr.TOKEN = pr.graph("GET", PAGE, fields="access_token")["access_token"]
print("::add-mask::" + pr.TOKEN)
bad = 0
for d in (ROOT / "fb_run.txt").read_text().split():
    if done.get(d, {}).get("status") == "scheduled":
        print(d, "already scheduled"); continue
    x = items[d]
    at = dt.datetime.fromisoformat(d + "T20:00:00").replace(tzinfo=ZoneInfo("America/New_York"))
    try:
        if at.timestamp() < time.time() + 1200:
            raise pr.GraphError("too close to posting time")
        s = pr.graph("POST", f"{PAGE}/video_reels", upload_phase="start")
        vid = s["video_id"]
        blob = (ROOT / "videos" / x["video"]).read_bytes()
        req = urllib.request.Request(s["upload_url"], data=blob, method="POST", headers={
            "Authorization": "OAuth " + pr.TOKEN, "offset": "0", "file_size": str(len(blob)),
            "Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                up = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise pr.GraphError("upload: " + e.read().decode(errors="replace")[:300]) from None
        if not up.get("success"):
            raise pr.GraphError(f"upload: {up}")
        f = pr.graph("POST", f"{PAGE}/video_reels", upload_phase="finish", video_id=vid, video_state="SCHEDULED",
                     scheduled_publish_time=str(int(at.timestamp())), description=x["caption"], is_ai_generated="true")
        if not f.get("success"):
            raise pr.GraphError(f"finish: {f}")
        done[d] = {"status": "scheduled", "video_id": vid, "post_id": f.get("post_id"), "video": x["video"], "ai_label_sent": True}
    except Exception as e:
        done[d] = {"status": "failed", "error": str(e).replace(pr.TOKEN, "<hidden>")}; bad = 1
    save(); print(d, done[d])
sys.exit(bad)
