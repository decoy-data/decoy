# QA node setup

Status: current

One-time setup for the two QA nodes, plus the manual recovery for a kept clone. The launcher runs
nothing here as root on a schedule, and no tester OS users exist. The values below are the ones in
`scripts/qa/proxy/topology.toml`; a guard test keeps both equal.

## Dell (Linux, rootless Podman)

The Dell is WSL2 Ubuntu 22.04 with rootless Podman 3.4. Keep everything on the WSL ext4 file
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

3. Start the proxy. It joins both networks, publishes no port and reads the checked-in config
   read-only. Run it from a checkout at the commit the pass uses.

   ```
   podman run -d --name qa-proxy --network qa-internal,qa-egress \
     --read-only --cap-drop=ALL --cap-add=SETUID,SETGID \
     -v "$PWD/scripts/qa/proxy/squid.conf:/etc/squid/squid.conf:ro" \
     docker.io/ubuntu/squid:6.6-24.04_beta@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029
   ```

   If rootless Podman refuses a container on two networks, stop. There is no fallback to host
   networking.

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

## Mac mini (Tart guest)

The Mac runs macOS 15 on Apple silicon with Tart 2.42.0. At most two guests run at once.

1. Keep the node user logged in at boot. A headless macOS 15 host needs an unlocked login
   keychain, or guests can fail to start.

2. Add the keychain probe item. Use a random value that is not a secret:

   ```
   security add-generic-password -a decoy-qa -s decoy-qa-keychain-probe -w "$(uuidgen)" -T /usr/bin/security
   security find-generic-password -a decoy-qa -s decoy-qa-keychain-probe -w > /dev/null
   ```

   The second command must exit 0. The launcher runs it before every pass and refuses the pass
   before `tart clone` when it exits nonzero or takes more than 10 seconds.

3. Check the NAT network. `Shared_Net_Address` and `Shared_Net_Mask` in
   `/Library/Preferences/SystemConfiguration/com.apple.vmnet.plist` must give `192.168.64.1` and
   `192.168.64.0/24` (an absent key means the vmnet default). Tart runs with its default NAT only.

4. Run Squid on the host from the pinned Homebrew package, with the same config the Dell uses:

   ```
   squid -N -f "$PWD/scripts/qa/proxy/squid.conf"
   ```

5. Make the base VM `qa-macos15-base` once from the pinned image:

   ```
   tart clone ghcr.io/cirruslabs/macos-sequoia-base@sha256:9221c8e58f8c16d20571fd17ea6ede7655cfb0256a9a5efc947bf81280949738 qa-macos15-base
   tart run --no-graphics qa-macos15-base
   ```

   In the guest, as the admin user:

   - add a standard user `qa` with no sudo rights;
   - install the agent CLI at the version the Containerfile pins (`AGENT_CLI_VERSION`);
   - copy the repository files into the same layout the image uses, root-owned and not writable by
     `qa`: `scripts/qa/submission.py` and `scripts/qa/io.py` to `/usr/local/lib/qa/`,
     `scripts/qa/image/qa-submit.py` to `/usr/local/lib/qa/image/qa-submit.py`, and a symlink
     `/usr/local/bin/qa-submit` to it;
   - install `scripts/qa/image/qa-entry.sh` as `/usr/local/bin/qa-entry`, root-owned, mode 0755;
   - install `scripts/qa/proxy/pf.qa.conf` as `/etc/pf.qa.conf`, root-owned, mode 0644;
   - check that no agent settings file exists for `qa` or as a managed settings file.

   Then `tart stop qa-macos15-base`. The launcher compares the SHA-256 of both copied modules and
   of `/etc/pf.qa.conf` with the repository files before each pass.

## Manual clone recovery

A clone is kept as `recovery-blocked` after three failed automatic tries. Its inbox still holds
findings. Recover them by hand, then delete the clone:

1. `tart list` and note the clone name `qa-<pass>-<tester>`.
2. Boot it without the tester share: `tart run --no-graphics <clone>`. If it will not boot, mount
   its disk image read-only on the host and copy the `inbox` folder out of the `qa` home.
3. Export the inbox: `tart exec <clone> sudo -n tar -C /Users/qa -cf - inbox > inbox.tar`, written
   with mode 0600 into `~/decoy-qa-runs/<pass>/<tester>/`.
4. Run the launcher's recovery for that pass. It validates the archive and publishes each
   candidate through the host `findings.write`, exactly as after a normal run.
5. Only after the launcher reports every candidate published or recorded: `tart stop <clone>` and
   `tart delete <clone>`, then confirm with `tart list` that it is gone.
