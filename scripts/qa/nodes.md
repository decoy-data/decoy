# QA node setup

Status: current

One-time setup for the Linux QA node. The launcher runs nothing here as root on a schedule, and no
tester OS users exist. The values below are the ones in
`scripts/qa/proxy/topology.toml`; a guard test keeps both equal.

## the Linux test machine (Linux, rootless Podman)

The the Linux test machine is WSL2 Ubuntu 22.04 with rootless Podman 3.4. Keep everything on the WSL ext4 file
system, never under `/mnt/c`, where file modes are not real.

1. Select the cgroupfs manager, because there is no systemd user session:

   ```
   mkdir -p ~/.config/containers
   printf '[engine]\ncgroup_manager = "cgroupfs"\n' >> ~/.config/containers/containers.conf
   ```

2. Create the two networks once. `qa-internal` has no route out and no DNS (`--disable-dns`).
   `qa-egress` is an ordinary bridge.

   ```
   podman network create --internal --disable-dns --subnet 10.89.7.0/24 qa-internal
   podman network create qa-egress
   ```

3. Start the proxy. It joins both networks, publishes no port and reads a copy of the checked-in
   config read-only. Make the copy at proxy start, from a checkout at the commit the pass uses, in a
   node-local folder. `launch preflight` hashes the file the running proxy mounted, so a later change
   in the checkout shows as a mismatch. The start row refuses to mount the repository file itself.

   ```
   (umask 077 && mkdir -p ~/.config/decoy-qa) && chmod 700 ~/.config/decoy-qa
   cp scripts/qa/proxy/squid.conf ~/.config/decoy-qa/squid.conf
   podman run -d --name qa-proxy --network qa-internal,qa-egress \
     --read-only --cap-drop=ALL --cap-add=SETUID,SETGID \
     -v "$HOME/.config/decoy-qa/squid.conf:/etc/squid/squid.conf:ro" \
     docker.io/ubuntu/squid:6.6-24.04_beta@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029
   ```

   After a node reboot the container is stopped. Start it again with `podman start qa-proxy`, or
   remove it and repeat this step with a fresh copy when the checked-in config changed. Then run
   `launch preflight` again.

   If rootless Podman refuses a container on two networks, stop. There is no fallback to host
   networking.

   Podman 3.4 writes the network config with CNI version 1.0.0. If the node's `firewall` plugin
   rejects it (`plugin firewall does not support config version "1.0.0"`), set `cniVersion` to
   `0.4.0` in `~/.config/cni/net.d/qa-internal.conflist`, as the default network has it. The the Linux test machine
   needs this.

4. Build the tester image from the repository root. The Containerfile copies exactly
   `scripts/qa/io.py` and `scripts/qa/submission.py`, so the launcher can compare their SHA-256
   with the repository files.

   ```
   podman build -f scripts/qa/image/Containerfile -t qa-tester .
   podman image inspect --format '{{.Digest}}' qa-tester
   ```

   Record the digest. The launcher runs the image by that digest.

5. Place the agent token on the node. It arrives over `ssh` on stdin at pass start, in a 0700
   folder as a 0600 file, at `~/.config/decoy-qa/agent-token`. It is never in argv and never in
   this file.

## Sandbox tests on the Linux test machine

The tests in `tests/e2e/qa` start a real Squid, two networks and tester containers. They run
only when `DECOY_QA_NODE_E2E=1` is set; without it every test skips, so a generic CI job never
touches Podman. With it, a missing prerequisite fails the run. Run them on a node that has no
`qa-proxy`, `qa-internal` or `qa-egress`, and use `-n 0` so the three modules share one process:

```
VMRUN_LINUX=1 ~/bin/vm-run cli <wt> 'DECOY_QA_NODE_E2E=1 $PY -m pytest tests/e2e/qa -n 0 -q -rs -p no:cacheprovider'
```

A lock file (`~/.cache/decoy-qa-e2e.lock`) lets one run own the node, so a second run fails at
once. The run tags its own images `localhost/qa-e2e-base-<id>` and `localhost/qa-e2e-stub-<id>` and
removes those tags only, so a `qa-tester` image from step 4 stays. Once the node holds the real
proxy, run these tests on another node.

## Starting and ending a pass

Start. Write the pass spec (the pass id, the bundle digest, the versions, the corpus seed and item
ids, one entry per tester). Build the corpus (`python -m scripts.qa.corpus.generate`, then `fetch`).
Then:

```
python -m scripts.qa.passes init --spec SPEC --run-root RUNS --corpus-root CORPUS --docs DOCS
python -m scripts.qa.launch preflight --pass PASS --run-root RUNS --findings-root FINDINGS \
  --image REF@sha256:... --bundle BUNDLE [--dist DIST]
```

`init` makes the pass folder once: the needles, the refusal set, a private copy of the docs, a
private copy of each corpus item, one context file and one brief per tester, and `pass.json`, which
holds the spec, the hashes of the copied corpus files and the assignments. `preflight` reads only
`pass.json`, refuses a node that is not ready (or a corpus copy that no longer matches what `init`
verified) and prints one launcher line per tester. Each line mounts only that tester's corpus item,
from the copy in the pass folder, never the live corpus. Run the printed lines. A pass folder is
never reused: a new pass gets a new id.

End. Triage the findings, run `python -m scripts.qa.findings publish`, then remove the token with
`python -m scripts.qa.launch remove-token NODE`.

## Mac testers (later slice)

Mac testers are not part of this slice. Their design (Tart guests, the keychain probe, the NAT
network check and the clone recovery) is parked under the git tag `qa-beta-s2-mac-wip` until the
owner decides whether macOS agent testers are wanted.
