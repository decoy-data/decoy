# QA node setup

Status: current

One-time setup for the Linux QA node. The launcher runs nothing here as root on a schedule, and no
tester OS users exist. The values below are the ones in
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

   Podman 3.4 writes the network config with CNI version 1.0.0. If the node's `firewall` plugin
   rejects it (`plugin firewall does not support config version "1.0.0"`), set `cniVersion` to
   `0.4.0` in `~/.config/cni/net.d/qa-internal.conflist`, as the default network has it. The Dell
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

## Mac testers (later slice)

Mac testers are not part of this slice. Their design (Tart guests, the keychain probe, the NAT
network check and the clone recovery) is parked under the git tag `qa-beta-s2-mac-wip` until the
owner decides whether macOS agent testers are wanted.
