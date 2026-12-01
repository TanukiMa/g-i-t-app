"""Is an older execution of the same Cloud Run job still running? (container mode `stalk`, first step)

Cloud Scheduler delivers "at least once": on 2026-12-01 at 16:30 JST it started g-i-t-stalk twice, 30 s apart. Both runs
fetched every site; the second could not push (the first had pushed meanwhile), deployed an older dashboard over the
first one for a minute and ended with exit 1, which raised the alert "ジョブが異常終了".

This script lists the executions of the job it runs in (Cloud Run Admin API v2, the job's own service account, which
needs run.executions.list = roles/run.viewer) and looks for another execution that has not finished and was created
before this one (same time: the smaller name wins). Only the newer one stops, so exactly one of two duplicates goes on.

Exit status: 0 = go on, 10 = an older execution is running (the caller ends with exit 0).
Anything that goes wrong (not on Cloud Run, no permission, API error) prints a warning and returns 0: the guard must
never stop a run that would have been the only one.
Options (environment): RUN_GUARD=0 switches the check off; GCP_PROJECT / GCP_REGION when the metadata server does not
say; RUN_GUARD_MAX_AGE_MIN (default 180): an unfinished execution older than this is not counted (task timeout is 50 min).
"""
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import requests

BUSY = 10
METADATA = "http://metadata.google.internal/computeMetadata/v1/"


def parse_time(text):
    """RFC 3339 with up to nanoseconds -> aware datetime (None for empty)."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", text or "")
    if not m:
        return None
    dt = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    if m.group(2):
        dt += timedelta(microseconds=int(float(m.group(2)) * 1_000_000))
    return dt


def metadata(path):
    try:
        res = requests.get(METADATA + path, headers={"Metadata-Flavor": "Google"}, timeout=5)
        return res.text.strip() if res.ok else None
    except requests.RequestException:
        return None


def older_running(executions, mine, now, max_age):
    """Names of the executions that have not finished, were created before `mine` and are not older than max_age.
    `executions`: dicts of the API (name, createTime, completionTime)."""
    by_name = {e["name"].rsplit("/", 1)[-1]: e for e in executions}
    me = by_name.get(mine)
    my_created = parse_time(me.get("createTime")) if me else None
    if my_created is None:
        return []
    found = []
    for name, e in by_name.items():
        if name == mine or e.get("completionTime"):
            continue
        created = parse_time(e.get("createTime"))
        if created is None or now - created > max_age:
            continue
        if created < my_created or (created == my_created and name < mine):
            found.append(name)
    return sorted(found)


def main():
    if os.environ.get("RUN_GUARD", "1").strip().lower() in ("0", "false", "no", "off"):
        print("Run guard: off (RUN_GUARD=0).")
        return 0
    job, mine = os.environ.get("CLOUD_RUN_JOB"), os.environ.get("CLOUD_RUN_EXECUTION")
    if not job or not mine:
        return 0  # not a Cloud Run job (local container): nothing to compare with
    try:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        project = os.environ.get("GCP_PROJECT") or project or metadata("project/project-id")
        region = os.environ.get("GCP_REGION") or (metadata("instance/region") or "").rsplit("/", 1)[-1] or "asia-northeast1"
        session = AuthorizedSession(credentials)
        url = f"https://run.googleapis.com/v2/projects/{project}/locations/{region}/jobs/{job}/executions"
        res = session.get(url, params={"pageSize": 20}, timeout=20)  # newest first; duplicates are seconds apart
        res.raise_for_status()
        executions = res.json().get("executions", [])
    except Exception as e:
        print(f"Run guard: could not list the executions of {job} ({type(e).__name__}: {e}); going on.")
        return 0
    max_age = timedelta(minutes=int(os.environ.get("RUN_GUARD_MAX_AGE_MIN", "180")))
    if not any(e["name"].rsplit("/", 1)[-1] == mine for e in executions):
        print(f"Run guard: {mine} is not in the list of {job}; going on.")
        return 0
    busy = older_running(executions, mine, datetime.now(timezone.utc), max_age)
    if busy:
        print(f"Run guard: {', '.join(busy)} of {job} started earlier and is still running; "
              f"{mine} is a duplicate start (Cloud Scheduler delivers at least once) and stops without doing anything.")
        return BUSY
    print(f"Run guard: no other execution of {job} is running.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
