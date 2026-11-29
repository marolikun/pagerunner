# Vibe / Le Chat platform feedback — 2026-11-29 (from a real PageRunner session)

Forwarded verbatim from the PO (Markus), plus the measured facts from the session.
Context: Studio HTTP connector `PiPageRunner` -> orchestrator app -> PageRunner on a
Raspberry Pi; jobs enqueued and results read back from Le Chat/Vibe via the connector
tools `enqueue_pagerunner_job` / `get_pagerunner_result`.

## What worked well

- Connector link (PageRunner on the Pi) is stable: enqueue jobs, read results, chunking
  via `part`/`part_size` works reliably.
- Canvas as the artifact output path: the embedded image renders cleanly and is directly
  visible on a phone.
- Bash + filesystem in the Vibe sandbox: ideal for checksum verification.

## What should improve

1. **Biggest problem: base64 / binary transfer.** The connector gateway truncates tool
   responses at ~2.4 KB (measured 2026-11-29 via `test_connector_http_call`:
   `truncated:true` above the limit, `truncated:false` below). After that, everything
   has to go through the API in 800-char parts and the human has to transcribe the data
   into files manually — error-prone (today 7 of 13 parts corrupt) and the biggest time
   sink of the session. **Wish: binary results (screenshots, files) as real attachments
   or a file-transfer channel, without a transcription loop.**
2. **`run_typescript` has no file access.** Tool results cannot be written directly to
   files, which forces the detour through the human as "copyist". A bridge
   (sandbox -> filesystem) would eliminate this whole error class.
3. **The 2.4 KB response limit should be an explicit, documented limit** instead of
   having to be found out by trial and error.

## Conclusion (PO)

The automation chain (chat -> connector -> Pi -> screenshot -> canvas) is convincing and
works. The bottleneck is purely the transfer of large blobs through the chat, not the
logic.

## Measured facts behind the feedback (2026-11-29, B-58 investigation)

- Gateway truncation limit ≈ 2.4 KB on connector tool responses; `screenshot_base64` is
  the last (largest) JSON field of `GET /api/intake/results/{job_id}` and is cut first.
  Probes: `b58-probe-0001/0005/0006`, `lan-port-0052/0054` — `screenshot=true&part=0&part_size=800`
  -> complete chunk (`truncated:false`); `part_size=3500` or whole image (`part=-1`)
  -> `truncated:true`.
- Workaround shipped server-side: readback defaults `part=0`, `part_size=800`
  (orchestrator commit `afba5a4`, patch `tools/patches/orchestrator-result-readback-chat-defaults.patch`)
  plus matching defaults in the connector spec `docs/orchestrator-intake.openapi.json`.
- Gateway request hold time: cut at ~15-20 s (long-poll `wait_s` capped at 10); fast poll
  bursts -> HTTP 429 (60 s window).

## Paste-ready issue text for Mistral (English)

See the bottom of this file for the sharpened issue format.

---

## Issue: large/binary tool results need a real file channel (connector gateway caps responses at ~2.4 KB)

**Area:** Le Chat / Vibe + Studio HTTP connectors (gateway), sandbox tools (`run_typescript`)

**Observed (2026-11-29, real session, HTTP connector to a self-hosted app):**
- Connector-gateway tool responses are truncated at ~2.4 KB (`truncated:true` in gateway
  test calls). Large JSON fields that sit last in the response body (e.g. base64
  screenshots) are cut first, so the field arrives empty/corrupt.
- Workaround today: server-side chunking (`part`/`part_size`) + manual reassembly by the
  human in chat — in our session 7 of 13 chunks were corrupted during manual
  transcription. Slow and error-prone.
- `run_typescript` results cannot be written to the sandbox filesystem, forcing the
  human to copy tool output into files by hand.
- The 2.4 KB cap is not documented anywhere; we had to find it by trial and error.

**Requests:**
1. Binary/file results (screenshots, artifacts) as real attachments or a file-transfer
   channel in tool results — no base64-through-chat, no manual transcription.
2. A filesystem bridge for `run_typescript` (write tool results to sandbox files).
3. Document the response-size limit (and any hold-time limit, ~15-20 s) explicitly in
   the connector/tool docs.

**Impact:** the automation chain chat -> connector -> device -> screenshot -> canvas
works end-to-end; the only bottleneck is moving large blobs through chat.
