# Maintaining calendar rules

UniMail keeps the original message, the facts extracted from it and the resulting calendar entry separately. This lets a maintainer change what a recognized event does without rewriting mail transport or calendar rendering.

## Follow one message

| Step | Code | What it owns |
| --- | --- | --- |
| Read MIME and iCalendar | [mailparse.py](../UniMail/app/mailparse.py) | Original text, attachment list, event UID, date, time zone and meeting update metadata |
| Classify the newest message | [analysis.py](../UniMail/app/analysis.py), `analyze` | Local recognition for campus mail and structured invites. The `DEFENSE`, `PERSONAL` and `PUBLIC` patterns appear here |
| Interpret ambiguous text | [analysis.py](../UniMail/app/analysis.py), `PROMPT`, `classify_api` and `validate` | The same fact format as the local path. For example, `options` holds proposed event starts and `deadline` holds a separate due date. Relative times use the message date and Europe/Berlin |
| Apply a decision | [storage.py](../UniMail/app/storage.py), `Store.apply` and `Store.decide` | Automatic placement, proposed dates, explicit user choices and the history of reschedules and cancellations |
| Show the result | [mailbox.js](../UniMail/app/ui/mailbox.js) and [calendar.js](../UniMail/app/ui/calendar.js) | Mail actions, lists, and the calendar. Sidebar counts use the effective state supplied by `Store.snapshot` |

The background worker calls `analyze`, then `Store.apply`. Deterministic iCalendar handling and plain-text recognition can both produce `defense`. The AI fallback can produce that kind too. When changing a category’s meaning, inspect all three paths. When changing only the action for an otherwise correctly classified message, start with `Store.apply`.

## Example change after graduation

Suppose a thesis presentation should become an optional notification, while an agreed project meeting should go on the calendar. The public baseline still uses the university policy. A maintainer can implement the workplace policy in these steps.

1. **Write the examples first.** In [test_calendar.py](../tests/test_calendar.py), use `message`, `invite` and `fake_provider` to create synthetic input. Give each test an explicit reference date. Check both the stored message state and the actual calendar events.
2. **Change the action for a defense.** In `Store.apply`, the branch for `confirmed`, `defense` and `reschedule` currently creates or updates an event when exactly one start time is known. Route a defense to `notice` for the new policy and retain its time options. The existing list action can then add it manually. Review the earlier `thread_event` matching branch so a new optional notice does not accidentally link to an unrelated active meeting.
3. **Reuse the existing meeting categories.** A scheduled, single company meeting can use `confirmed`. A choice between Tuesday and Thursday uses `proposal`. If a team uses a predictable mail template, recognize it in `analyze` and keep the AI instructions consistent for free-form messages. The subject “Team meeting” alone provides insufficient evidence of agreement.
4. **Exercise updates as well as first invitations.** Check a changed time, a cancellation, a duplicate message and a manually edited appointment. Preserve references to the original email and respect manual decisions.
5. **Choose the scope for old mail.** New mail uses the revised policy on processing. Reclassifying historical mail or migrating existing calendar entries is a separate, explicit decision. Existing rows can still contain `defense`, including after a backup restore.

| Synthetic message | Expected behavior under the example workplace policy |
| --- | --- |
| “FA-Vortrag”, with a date in the body or a single ICS event | Notification with time and manual add action |
| “Our team meeting is confirmed for Tuesday at 10” | One active event at the specified time |
| “Would Tuesday at 10 or Thursday at 2 work?” | One pending proposal with two options |
| “Please register by Friday” | Notification with a deadline |
| A calendar invite with an `RRULE` for every Monday | Manual review under the current parser |

Recurring series require expansion, exceptions and cancellation handling. Changing the meeting keyword alone will not implement those semantics. The regression `test_recurring_unknown_zone_require_review` records the current behavior.

## Check the change

From the repository root with the development environment installed, run the calendar tests first, then the full suite.

~~~powershell
python -m unittest discover -s tests -p test_calendar.py -v
python -m unittest discover -s tests -p "test_*.py" -v
~~~

The synthetic mail tests cover explicit decisions, old proposals, optional invitations, duplicate events, proposed moves and reschedule history. [Development and portable UI verification](../CONTRIBUTING.md) also explains how to check the review list, sidebar counts and reading position in the packaged app.
