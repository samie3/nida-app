# SIM Box service (GPL, separate)

Asterisk 20 + chan_quectel (EC25 modems) + `health_reporter.py`. Runs on the small Linux PC that holds
the modems. **Not part of the Nida product code:** Asterisk and chan_quectel are GPL, so they live in
their own container and Nida only talks to them over the network (ARI on port 8088, AudioSocket to
the voice-worker on port 9092). Nothing here is imported by api/web/voice-worker/jobs.

- Setup for the owner: [`docs/SIMBOX_SETUP.md`](../../docs/SIMBOX_SETUP.md)
- Start (same machine as Nida): `docker compose --profile simbox up -d --build`
- Config templates: `config/` (filled from `.env` by `entrypoint.sh`)
- Health reporter tests: `pip install -r requirements-dev.txt && pytest`
