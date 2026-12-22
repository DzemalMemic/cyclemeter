# Weekly Linux PMU fallback

The timer starts every Tuesday at 12:13 in `Europe/Sarajevo`. Its service gives
GitHub Actions 20 minutes to create the native scheduled run. When any native run
exists for that slot on `main`, the service leaves its outcome to GitHub Actions.
If no run exists, it requests a PMU-only dispatch for the slot.

Use these units with the dedicated `cyclemeter-pmu` runner and Python 3.9 or later
with system time-zone data. Install both units in `/etc/systemd/system` and install
`tools/pmu_weekly.py` as `/usr/local/libexec/cyclemeter-pmu-weekly.py`. Supply a
fine-grained GitHub token scoped to Cyclemeter with Actions write permission at
`/etc/cyclemeter-pmu-fallback/github-token`, readable only by root. systemd passes
the credential to the fallback service under its own dynamic user.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now cyclemeter-pmu-fallback.timer
systemctl list-timers cyclemeter-pmu-fallback.timer
journalctl -u cyclemeter-pmu-fallback.service
```

The timer can catch up later on the same Tuesday after a reboot. The fallback
reserves its dispatch before sending it and keeps that reservation if the
response is ambiguous, so an operator can check GitHub before retrying. The runner
also claims the slot before any measurement. GitHub may still show two workflow
records if a native run arrives late. At most one of them executes the weekly
PMU measurements on the dedicated runner. Ordinary manual PMU runs have no slot
claim. The weekly claim is retained even if the run fails or is `INCONCLUSIVE`.
