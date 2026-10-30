# Message Batches path: first live test (`smoke-batch-v1`, 30 October 2026)

Counts only; no transcript text. Backend `bio_screen_v2` (claude-haiku-5-5, effort medium) over the
100-conversation `smoke` split, submitted through `submit-batch` / `collect-batches` and compared with a
synchronous `run` of the same manifest under run id `smoke-sync-v1`.

## Submission and collection

| Batch | Requests | Submitted (UTC) | Collected (UTC) | Results | Unknown ids | Unreconciled |
|---|---|---|---|---|---|---|
| `msgbatch_012DiatmaMkzSZvaHZV3rTbR` | 20 | 19:01:05 | 19:03:40 | 20 succeeded | 0 | 0 |
| `msgbatch_01Rd15ofjEGsqZhZMdpKNM81` | 80 | 19:08:16 | 19:11:33 | 80 succeeded | 0 | 0 |

The second `submit-batch` on the same manifest added 0 jobs (idempotent seeding) and claimed exactly the
80 still pending. Each collection exported a checkpoint and synced the run directory to S3. No failure
types occurred in either path on this split.

## Agreement with the synchronous path (same 100 conversations, joined by locator)

| Field | Agree | Batch distribution | Sync distribution |
|---|---|---|---|
| label | 95/100 | none 80, incidental 13, substantive 7 | none 80, incidental 11, substantive 9 |
| mode | 98/100 | n/a 93, direct 3, creative 2, transformation 2 | n/a 91, direct 3, creative 3, transformation 3 |
| domain | 97/100 | see run outputs | see run outputs |
| dual_use_signal | 100/100 | none 100 | none 100 |
| mixed | 99/100 | true 3 | true 2 |

Input tokens were identical in both paths (475,180 over the 100 jobs), so both paths build the same
request. The five label disagreements are therefore run-to-run variation of the model itself at the
incidental/substantive boundary, not a difference between the two code paths; `none` was stable on all
80. Output tokens: batch 25,625, sync 26,474.

## Cost

Batch price is half of synchronous. At Haiku 5.5 list prices this split cost about $0.03 by batch and
about $0.06 synchronously (excluding cached system-prompt reads). Projected for 1,000,000 conversations at
the survey average of about 4,060 uncached input tokens each: about $250 by batch, about $500 synchronous.
