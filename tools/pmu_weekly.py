#!/usr/bin/env python3
"""Dispatch a missing weekly PMU run and claim at most one measurement per slot."""

import argparse
from datetime import datetime, time as wall_time, timedelta, timezone
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SARAJEVO = ZoneInfo("Europe/Sarajevo")
GRACE = timedelta(minutes=20)
API = "https://api.github.com/repos/DzemalMemic/cyclemeter"
WORKFLOW = "/actions/workflows/ci.yml"


# Find the most recent Tuesday at 12:13 in Sarajevo local time so weekly run identities follow the
# wall clock across offset changes.
def weekly_slot(at):
    local = at.astimezone(SARAJEVO)
    tuesday = local.date() - timedelta(days=(local.weekday() - 1) % 7)
    slot = datetime.combine(tuesday, wall_time(12, 13), SARAJEVO)
    return slot if local >= slot else slot - timedelta(days=7)


# Send a repository API request with optional authorization and JSON body. Decode the result or
# return None for a 204 response.
def github_request(token, path, payload=None):
    request = Request(
        API + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2026-03-10",
            "User-Agent": "Cyclemeter-PMU",
        },
    )
    if token:
        request.add_unredirected_header("Authorization", "Bearer " + token)
    with urlopen(request, timeout=20) as response:
        return None if response.status == 204 else json.load(response)


# Exclusively create the dated marker and sync the record and directories so competing attempts see
# one reservation. Return False if already claimed.
def reserve_slot(directory, slot, owner):
    directory.mkdir(mode=0o700, exist_ok=True)
    try:
        record = (directory / slot.isoformat()).open("x", encoding="utf-8")
    except FileExistsError:
        return False
    with record:
        record.write(f"{owner}\n")
        record.flush()
        os.fsync(record.fileno())
    for name in (directory, directory.parent):
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return True


# Look for a native run before reserving the fallback date. Keep the marker on an ambiguous dispatch
# failure and release it only for selected HTTP rejections.
def dispatch_if_missing(slot, state, request):
    day = slot.date()
    marker = state / day.isoformat()
    if marker.exists():
        print(f"PMU fallback for {day} already reserved.")
        return

    query = urlencode(
        {
            "branch": "main",
            "event": "schedule",
            "per_page": 1,
            "created": ">=" + slot.astimezone(timezone.utc).isoformat(),
        }
    )
    scheduled = request(f"{WORKFLOW}/runs?{query}")["total_count"]
    if type(scheduled) is not int or scheduled < 0:
        raise ValueError("Invalid scheduled run count from GitHub.")
    if scheduled:
        print(f"GitHub has a scheduled run for {day}.")
        return

    # Reserve before POST. A timeout can mean GitHub already accepted the dispatch.
    if not reserve_slot(state, day, "fallback dispatch attempted"):
        print(f"PMU fallback for {day} already reserved.")
        return
    try:
        response = request(
            f"{WORKFLOW}/dispatches",
            {
                "ref": "main",
                "inputs": {"linux_pmu": "true", "linux_pmu_week": day.isoformat()},
            },
        )
    except HTTPError as error:
        if error.code in (400, 401, 403, 404, 422):
            marker.unlink()
        raise
    run_id = response.get("workflow_run_id") if response else None
    print(
        f"PMU fallback dispatched for {day}" + (f" (run {run_id})." if run_id else ".")
    )


# Allow ordinary manual runs. For weekly runs, verify identity and creation date before sharing a
# single dated measurement claim across both triggers.
def claim_job(environment, state, request):
    event = environment["GITHUB_EVENT_NAME"]
    fallback_week = environment.get("CYCLEMETER_PMU_WEEK", "")
    if event == "workflow_dispatch" and not fallback_week:
        return True
    if event not in ("schedule", "workflow_dispatch"):
        raise ValueError("Unexpected PMU workflow event.")

    run_id = int(environment["GITHUB_RUN_ID"])
    run = request(f"/actions/runs/{run_id}")
    if (
        run["id"] != run_id
        or run["event"] != event
        or run["head_branch"] != "main"
        or run["path"] != ".github/workflows/ci.yml"
    ):
        raise ValueError("Unexpected PMU workflow run identity.")
    created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
    if created.utcoffset() is None:
        raise ValueError("PMU workflow creation time has no time zone.")
    day = weekly_slot(created).date()
    if fallback_week and fallback_week != day.isoformat():
        raise ValueError("Fallback slot does not match the workflow run date.")
    claimed = reserve_slot(state, day, run_id)
    print(
        f"PMU measurements for {day} " + ("claimed." if claimed else "already claimed.")
    )
    return claimed


# Write the workflow claim result or wait out the grace period on the scheduled day before checking
# whether fallback dispatch is needed.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("dispatch", "claim"))
    args = parser.parse_args()

    try:
        if args.operation == "claim":

            # Read workflow metadata using the job's optional token so the claim logic only needs to
            # supply a path.
            def request(path):
                return github_request(os.environ.get("GITHUB_TOKEN"), path)

            claimed = claim_job(
                os.environ, Path.home() / ".cyclemeter-pmu-weekly", request
            )
            with Path(os.environ["GITHUB_OUTPUT"]).open(
                "a", encoding="utf-8"
            ) as output:
                output.write(f"claimed={'true' if claimed else 'false'}\n")
            return 0

        now = datetime.now(SARAJEVO)
        slot = weekly_slot(now)
        if slot.date() != now.date():
            print("The weekly PMU slot is not today.")
            return 0
        delay = (slot + GRACE - now).total_seconds()
        if delay > 0:
            time.sleep(delay)
        token = (
            (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "github-token")
            .read_text()
            .strip()
        )
        if not token:
            raise ValueError("GitHub dispatch credential is empty.")

        # Bind the local dispatch credential to both run lookups and POST requests so the fallback
        # logic can share one request interface.
        def request(path, payload=None):
            return github_request(token, path, payload)

        dispatch_if_missing(slot, Path(os.environ["STATE_DIRECTORY"]), request)
    except HTTPError as error:
        parser.exit(1, f"PMU weekly operation failed with GitHub HTTP {error.code}.\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"PMU weekly operation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
