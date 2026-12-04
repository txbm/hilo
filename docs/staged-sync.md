# Stage shared desktop settings and Pi snapshots

Use a dedicated drive and a local allowlist instead of syncing your home directory or an active config tree. Both Macs need the same drive label and can use different local paths in their allowlists. The helper requires Python 3.9+ on macOS or Linux.

```sh
mkdir -m 700 ~/shared-state
hilo add --drive ~/shared-state --as desktop-state
```

Keep the profile **outside** the shared drive. Example `~/hilo-sync.json`:

```json
{
  "alacritty.toml": ".config/alacritty/alacritty.toml",
  "tmux.conf": ".tmux.conf",
  "dredd-status.sh": ".config/tmux/dredd-status.sh"
}
```

Add a separate, credential-free MCP definition to the local allowlist only if you intend to publish it. Keep the MCP tokens and authentication files local. Stage and review scripts like code; the helper copies files but does not execute them or reload applications.

From a checked-out repository, publish an entry on one Mac, and review and apply it on the other:

```sh
python3 scripts/staged-sync.py --stage ~/shared-state --profile ~/hilo-sync.json publish-config tmux.conf
python3 scripts/staged-sync.py --stage ~/shared-state --profile ~/hilo-sync.json review-config tmux.conf
python3 scripts/staged-sync.py --stage ~/shared-state --profile ~/hilo-sync.json apply-config tmux.conf --sha256 REVIEWED_HASH
```

`apply-config` checks the exact bytes reviewed and will not apply a newer revision by accident. Back up any local edits before replacing a config. Keep the shared drive distinct from the active config destinations.

## Pi handoffs

Export a session to JSONL in Pi, review its contents, then publish a snapshot:

```sh
python3 scripts/staged-sync.py --stage ~/shared-state publish-session /path/to/handoff.jsonl
```

The filename is a content hash, so repeated publication of the same export is idempotent. The helper never overwrites a snapshot. This does not prevent other writers to the Hilo drive from editing or deleting files; verify the hash if the source of the snapshot is in doubt. On the other Mac, use `pi --fork /path/to/synced/snapshot.jsonl` from the matching checkout. Never give two Pi processes the same writable session file. JSONL may contain transcript contents and tool outputs; the helper checks the format but does not redact it.
