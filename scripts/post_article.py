#!/usr/bin/env python3
"""Publish queued articles to currentaffair247.com (WordPress REST API).

articles/<id>/article.json fields:
  action   "save" (default: create, or update when post_id is set),
           "check" (login test only), "trash" (needs post_id and expect_slug; recoverable), "read" (block markup of a published post), "snippet_read"/"snippet_write" (one named Code Snippets snippet; write needs expect_old_code and new_code) or "delete_draft" (needs post_id; drafts only)
           "ads_txt": create the one snippet that serves /ads.txt (publisher_id)
           "page_edit": one small text replacement on the About or Contact page (page_slug, pattern, replacement; needs exactly one match; page text is never logged)
  post_id  existing post to update
  post     WordPress fields: title, slug, content, excerpt, categories, status, date, featured_media
  image    optional {url | file, filename, alt, caption}; becomes the featured image
  meta     optional Rank Math meta, e.g. rank_math_focus_keyword, rank_math_description
Result: articles-log/<id>.json. Credentials come only from the environment.
"""
import base64, json, os, pathlib, re, shutil, sys, time
import urllib.error, urllib.parse, urllib.request

SITE = "https://currentaffair247.com/wp-json"
USER = os.environ.get("WP_USER", "").strip()
PW = os.environ.get("WP_APP_PASSWORD", "").strip()
AUTH = "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()
UA = "Mozilla/5.0 (compatible; CurrentAffairsPublisher/1.0; +https://currentaffair247.com)"
POST_FIELDS = {"title", "slug", "content", "excerpt", "categories", "status", "date", "featured_media"}


def api(method, path, body=None, headers=None):
    h = {"Authorization": AUTH, "User-Agent": UA, "Accept": "application/json"}
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(SITE + path, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            d = json.loads(raw)
            msg = f"{d.get('code')}: {d.get('message')}"
        except Exception:
            msg = "non-JSON reply (possibly blocked by the host)"
        raise RuntimeError(f"{method} {path.split('?')[0]} -> HTTP {e.code} {msg}") from None
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError(f"{method} {path.split('?')[0]} -> non-JSON reply") from None


def upload_image(folder, img):
    if img.get("file"):
        data = (folder / pathlib.Path(img["file"]).name).read_bytes()
    else:
        if not img["url"].startswith("https://"):
            raise RuntimeError("image url must be https")
        req = urllib.request.Request(img["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=90) as r:
            data = r.read()
    if data[:3] == b"\xff\xd8\xff":
        ctype, ext = "image/jpeg", ".jpg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        ctype, ext = "image/png", ".png"
    else:
        raise RuntimeError("image is not a JPEG or PNG")
    stem = "".join(c for c in pathlib.Path(img.get("filename", "photo")).stem if c.isalnum() or c in "-_")
    m = api("POST", "/wp/v2/media", data, {
        "Content-Type": ctype,
        "Content-Disposition": f'attachment; filename="{stem or "photo"}{ext}"'})
    return m["id"]


def run(folder, out):
    job = json.loads((folder / "article.json").read_text("utf-8"))
    action = job.get("action", "save")
    me = api("GET", "/wp/v2/users/me?context=edit")
    caps = me.get("capabilities", {})
    out["login"] = "ok"
    out["can_publish"] = bool(caps.get("publish_posts"))
    out["can_upload"] = bool(caps.get("upload_files"))
    if action == "check":
        return
    pid = int(job["post_id"]) if job.get("post_id") else None
    if action == "delete_draft":
        cur = api("GET", f"/wp/v2/posts/{pid}?context=edit")
        if cur["status"] != "draft":
            raise RuntimeError("refusing to delete: post is not a draft")
        media = cur.get("featured_media")
        api("DELETE", f"/wp/v2/posts/{pid}?force=true")
        if media and job.get("delete_image"):
            api("DELETE", f"/wp/v2/media/{media}?force=true")
        out["deleted"] = pid
        return
    if action == "read":  # block markup of a post that is already public
        cur = api("GET", f"/wp/v2/posts/{pid}?context=edit")
        if cur["status"] != "publish":
            raise RuntimeError("refusing to read: post is not published")
        out.update(post_id=pid, title=cur["title"]["raw"], excerpt=cur["excerpt"]["raw"],
                   content=cur["content"]["raw"])
        return
    if action in ("snippet_read", "snippet_write"):  # Code Snippets plugin; approved by Hajra Dec 26, 2026
        name = job["snippet_name"]  # exact snippet name, e.g. "CA – Articles: Reviewed by H. J. Siddiqui"
        lst = api("GET", "/code-snippets/v1/snippets")
        hits = [x for x in lst if (name in str(x.get("name")) if job.get("name_contains") else x.get("name") == name)]
        if len(hits) != 1:
            raise RuntimeError(f"expected exactly one snippet named {name!r}, found {len(hits)}; names: " + " | ".join(str(x.get("id")) + "=" + str(x.get("name")) for x in lst)[-500:])
        sn = hits[0]
        out.update(snippet_id=sn["id"], snippet_active=sn.get("active"), snippet_scope=sn.get("scope"),
                   snippet_code=sn.get("code"))
        if action == "snippet_write":
            if job.get("expect_old_code") != sn.get("code"):
                raise RuntimeError("refusing to write: current snippet code differs from expect_old_code")
            api("PUT", f"/code-snippets/v1/snippets/{sn['id']}", {"code": job["new_code"]})
            new = api("GET", f"/code-snippets/v1/snippets/{sn['id']}")
            out.update(snippet_code_after=new.get("code"), snippet_active_after=new.get("active"))
        return
    if action == "ads_txt":  # serves /ads.txt from one fixed snippet; approved by Hajra Jan 1, 2027
        pub = job["publisher_id"]
        if not re.fullmatch(r"pub-[0-9]{16}", pub):
            raise RuntimeError("publisher_id is not valid")
        name = "CA – ads.txt (Google AdSense)"
        if any(x.get("name") == name for x in api("GET", "/code-snippets/v1/snippets")):
            raise RuntimeError("the ads.txt snippet already exists")
        code = ("add_action( 'init', function () {\n"
                "    $path = (string) wp_parse_url( $_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH );\n"
                "    if ( '/ads.txt' !== $path ) {\n        return;\n    }\n"
                "    do_action( 'litespeed_control_set_nocache', 'ads.txt' );\n"
                "    status_header( 200 );\n"
                "    header( 'Content-Type: text/plain; charset=utf-8' );\n"
                f"    echo \"google.com, {pub}, DIRECT, f08c47fec0942fa0\\n\";\n"
                "    exit;\n}, 0 );\n")
        sn = api("POST", "/code-snippets/v1/snippets", {
            "name": name, "code": code, "scope": "front-end", "active": True,
            "desc": "Shows the AdSense line at /ads.txt. To undo: deactivate."})
        out.update(snippet_id=sn.get("id"), snippet_active=sn.get("active"), snippet_scope=sn.get("scope"),
                   snippet_code=sn.get("code"), snippet_error=sn.get("code_error"))
        return
    if action == "page_edit":  # small text fix on two fixed pages; requested by Hajra Dec 31, 2026
        slug = job["page_slug"]
        if slug not in ("about", "contact"):
            raise RuntimeError("refusing to edit: page is not About or Contact")
        pages = api("GET", f"/wp/v2/pages?slug={slug}&context=edit")
        if len(pages) != 1:
            raise RuntimeError(f"expected one page, found {len(pages)}")
        raw = pages[0]["content"]["raw"]
        hits = list(re.finditer(job["pattern"], raw))
        if len(hits) != 1 or len(hits[0].group(0)) > 200:
            raise RuntimeError(f"refusing to edit: {len(hits)} matches, or the match is too long")
        new = hits[0].expand(job["replacement"]).join([raw[:hits[0].start()], raw[hits[0].end():]])
        api("POST", f"/wp/v2/pages/{pages[0]['id']}", {"content": new})
        after = api("GET", f"/wp/v2/pages/{pages[0]['id']}?context=edit")
        out.update(page_id=pages[0]["id"], page_slug=slug, page_status=after["status"],
                   chars_before=len(raw), chars_after=len(after["content"]["raw"]),
                   saved_as_sent=after["content"]["raw"] == new)
        return
    if action == "trash":  # recoverable in WordPress for 30 days
        cur = api("GET", f"/wp/v2/posts/{pid}?context=edit")
        if job.get("expect_slug") != cur["slug"]:
            raise RuntimeError("refusing to trash: expect_slug does not match")
        api("DELETE", f"/wp/v2/posts/{pid}")
        out["trashed"] = pid
        return
    if action != "save":
        raise RuntimeError("unknown action")
    post = {k: v for k, v in job.get("post", {}).items() if k in POST_FIELDS}
    if not pid and post.get("slug"):
        q = urllib.parse.urlencode({"slug": post["slug"], "status": "publish,future,draft", "_fields": "id"})
        if api("GET", "/wp/v2/posts?" + q):
            raise RuntimeError("a post with this slug already exists; set post_id to update it")
    if job.get("image"):
        mid = upload_image(folder, job["image"])
        out["media_id"] = mid  # recorded first, so a retry can reuse it
        api("POST", f"/wp/v2/media/{mid}", {"alt_text": job["image"].get("alt", ""),
                                             "caption": job["image"].get("caption", "")})
        post["featured_media"] = mid
    # Save as draft until the SEO fields are in place, then set the final status.
    final = {k: post.pop(k) for k in ("status", "date") if k in post} if not pid else {}
    if not pid:
        post["status"] = "draft"
    p = api("POST", f"/wp/v2/posts/{pid}" if pid else "/wp/v2/posts", post) if post else api("GET", f"/wp/v2/posts/{pid}")
    pid = p["id"]
    out["post_id"] = pid
    if job.get("meta"):
        api("POST", "/rankmath/v1/updateMeta", {"objectType": "post", "objectID": pid, "meta": job["meta"]})
        out["meta"] = "ok"
    if final:
        api("POST", f"/wp/v2/posts/{pid}", final)
    p = api("GET", f"/wp/v2/posts/{pid}?context=edit")
    out.update(post_status=p["status"], link=p["link"], date=p["date"], date_gmt=p["date_gmt"],
               featured_media=p["featured_media"])


def main():
    failed = False
    logs = pathlib.Path("articles-log")
    logs.mkdir(exist_ok=True)
    for f in sorted(pathlib.Path("articles").glob("*/article.json")):
        folder, out = f.parent, {"id": f.parent.name}
        try:
            if not USER or not PW:
                raise RuntimeError("secrets WP_USER / WP_APP_PASSWORD are missing")
            run(folder, out)
            out["result"] = "ok"
        except Exception as e:
            failed = True
            msg = str(e)
            for s in (AUTH, PW, USER):
                if s:
                    msg = msg.replace(s, "***")
            out.update(result="failed", error=msg[:500])
        out["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        (logs / f"{folder.name}.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
        shutil.rmtree(folder)  # never retried by accident; push again to retry
        print(folder.name, out["result"], out.get("error", ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
