# Schedule a report

Use `/cron` in Telegram to list, refresh, enable or pause jobs individually
or together. To create a job, tell the agent what to check, when to run it,
which time zone to use and where to send the result. Review the saved job
before trusting it with unattended work.

## Review a job

Ductor watches `cron_jobs.json` in the agent home. Each entry in `jobs` has
a schedule, task folder and agent instruction. Keep the corresponding
`workspace/cron_tasks/<task_folder>/` directory and its scripts under your
control. One-shot requests can run **on the host** even with [Docker](infra.md)
enabled. Inspect any provider, model, reasoning or CLI overrides.

- A schedule such as `0 9 * * 1-5` runs at 09:00 on weekdays. The job's
  `timezone` takes priority over `user_timezone`, then the host zone and UTC.
  Set `quiet_start` and `quiet_end` on the job to skip runs during those hours
  in the user's time zone. Heartbeat quiet hours are independent.
- Jobs and [webhook tasks](webhook.md) with the same `dependency` run in
  sequence. Other jobs can overlap.
- Set `transport`, `chat_id` and an optional `topic_id` deliberately.
  Zero or omitted `chat_id` means broadcast. Check [fallback routing](bus.md)
  before scheduling anything sensitive. `silent_on_success` suppresses
  successful reports while keeping error notifications.

## Skip an unnecessary model call

`cron_preflight.enabled` defaults to `false`. Enabling it lets the bot run
each job's `scripts/preflight.py` with host Python. Review **all** these
scripts first. Exit zero with `HEARTBEAT_OK` as the last nonempty output
line to skip the provider and delivery. The status becomes `success:preflight`.
Use `cron_preflight.skip_marker` to change the token. A missing script,
failure or timeout (15 seconds by default) lets the job proceed. Never rely
on this check for authorization.

## Delivery retry

Compare `last_run_status` with `last_delivery_status` in the job record.
A run can succeed while delivery fails. Check `last_delivery_error` and
protect `last_result_text`, which can contain the complete failed report.

Set `cron_delivery_retry.enabled` to `true` and restart to resend saved
reports without rerunning the job. The default sweep interval is 300 seconds
and the limit is 12 attempts. Check `next_delivery_retry_at` before resending
manually. A lost acknowledgement can cause duplicate messages.

## Discussing delivered reports

Set `inject_into_session` on a targeted job or pass `--inject-into-session`
to `cron_add.py` or `cron_edit.py`. Use `cron_edit.py <job-id> --no-inject-into-session`
to turn it off. A successful delivery then adds the latest report as quoted,
untrusted context to the next normal message in that agent, transport, chat
and topic. No extra model call is needed.

Failed, silent, broadcast and acknowledgement-only results are excluded.
The in-memory copy expires after 24 hours, a session reset or a restart.
Ductor keeps up to 128 targets per agent and 8,000 characters per report.
It filters common credentials and paths. Keep secrets out of reports.

[Bot guides](README.md) · [Heartbeat](heartbeat.md) · [Cron observer](../../ductor_bot/cron/observer.py)
