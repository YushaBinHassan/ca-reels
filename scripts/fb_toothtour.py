"""Schedule Tooth Tour Facebook Reels (New York time from schedule.json, 19:00 if missing) with the AI label on.

Only the Tooth Tour Page. Dates come from toothtour/fb_run.txt, one per line.
A line "YYYY-MM-DD replace" swaps an already scheduled reel for the current video file: the new copy is
scheduled first, then the old copy is deleted, only if it is still unpublished.
Never publishes right away. Results: toothtour/log/fb_ai.json
"""
import datetime as dt, json, os, pathlib, sys, time, urllib.error, urllib.request
from zoneinfo import ZoneInfo

os.environ["IG_USER_ID"] = "unused"
import post_reel as pr

PAGE = "1471947959343225"  # Tooth Tour only
ROOT = pathlib.Path(__file__).resolve().parent.parent / "toothtour"
LOG = ROOT / "log" / "fb_ai.json"

done = json.loads(LOG.read_text()) if LOG.exists() else {}
items = {x["date"]: x for x in json.loads((ROOT / "schedule.json").read_text("utf-8"))}
save = lambda: LOG.write_text(json.dumps(done, indent=2) + "\n")
pr.TOKEN = pr.graph("GET", PAGE, fields="access_token")["access_token"]
print("::add-mask::" + pr.TOKEN)
bad = 0


def delete(vid):
    req = urllib.request.Request(f"{pr.GRAPH}/{vid}", method="DELETE", headers={"Authorization": "Bearer " + pr.TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise pr.GraphError("delete: " + e.read().decode(errors="replace")[:300]) from None
    if res is not True and not res.get("success"):
        raise pr.GraphError(f"delete: {res}")


for line in (ROOT / "fb_run.txt").read_text().splitlines():
    d, *opt = line.split() or [""]
    if not d:
        continue
    old = done.get(d, {}) if "replace" in opt else {}
    if old.get("replaced_video_id"):
        print(d, "already replaced"); continue
    if not old and done.get(d, {}).get("status") == "scheduled":
        print(d, "already scheduled"); continue
    x = items[d]
    at = dt.datetime.fromisoformat(f"{d}T{x.get('time', '19:00')}:00").replace(tzinfo=ZoneInfo("America/New_York"))
    vid = None
    try:
        if old:
            info = pr.graph("GET", old["video_id"], fields="published")
            if info.get("published") is not False:
                raise pr.GraphError(f"old copy is not an unpublished reel: {info}")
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
        if old:
            try:
                delete(old["video_id"])
            except Exception:
                delete(vid)  # keep exactly one copy: undo the new one
                raise
            done[d]["replaced_video_id"] = old["video_id"]
    except Exception as e:
        err = str(e).replace(pr.TOKEN, "<hidden>"); bad = 1
        done[d] = {**old, "replace_error": err} if old else {"status": "failed", "error": err}
    save(); print(d, done[d])
sys.exit(bad)
