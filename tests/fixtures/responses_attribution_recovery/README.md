# Offline Responses attribution replay

These synthetic vectors recover the review-only evidence boundary from [CloudBank #1634](https://github.com/AUo959/aurora-cloudbank-symbolic/pull/1634). They cover child attribution in a tool continuation and receipt, omitted root attribution, coordination metadata without private content, and rejection of undeclared tools, unknown snapshot sections, and duplicate calls. They are not an enablement path, a live model evaluation, or evidence of compatibility with the current SDK.

`verify_replay.py` accepts only the archived source from commit `53cc3a88b9f104f5eb6aab938cb6de88420e89aa`, checked by SHA-256 before execution. It injects an in-memory client, denies socket connections, and checks that no fallback route was called. Python standard library only; do not pass a key or use the archived script's live CLI.

From a disposable checkout with the archived commit available locally:

```sh
archive="$(mktemp)"
git show 53cc3a88b9f104f5eb6aab938cb6de88420e89aa:scripts/spikes/responses_multi_agent_readonly.py > "$archive"
python3 tests/fixtures/responses_attribution_recovery/verify_replay.py "$archive"
```

The old harness itself and its dependency pin remain in the source PR, not in this recovery fixture. Reusing these vectors with another adapter is a separate compatibility exercise.
