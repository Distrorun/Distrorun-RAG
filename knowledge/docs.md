# DistroRun YAML Schema Reference

DistroRun uses a declarative YAML file to define a custom Linux OS image and produces a bootable artifact (live ISO, qcow2 disk image, or USB image with persistence).

## Required Fields
- `version` (string): Config file version, e.g. `"1"`, `"1.0"`, `"1.0.12"`.
- `name` (string): Human-readable build name (e.g. `my-fedora-server`). Used for the default output filename and, when no users are defined, as the system hostname.
- `distro` (object): Target OS definition. Must contain `base`.
- `users` (array): At least one user must be defined.

## `distro` Object
- `base` (string, required): Target distribution. Allowed values: `fedora`, `alpine`.
- `type` (string, optional): System profile.
  - For Fedora: `server` (default, headless) or `workstation` (GNOME desktop, GDM, Firefox).
  - For Alpine: ignored — Alpine is always a minimal server.

## `packages` (optional)
Array of strings. Packages to install via the distro's package manager (`dnf` for Fedora, `apk` for Alpine).
Do NOT include base system packages (systemd, kernel, NetworkManager, openrc, openssh-server) — the engine installs those automatically based on `distro.base` and `distro.type`.

## `users` (required)
Array of objects. Each user must have:
- `name` (string): UNIX username (e.g. `root`, `admin`).
- `password` (string): Plain-text password (hashed at build time via SHA-512 / `chpasswd`; never stored in the final image).

The first user's name is also written to `/etc/hostname`.

On Fedora, non-root users are added to the `wheel` group automatically — this grants sudo via the default `%wheel ALL=(ALL) ALL` rule.

## `services` (optional)
Object with one key:
- `enable` (array of strings): Services to start at boot.
  - Fedora: systemd unit names (e.g. `sshd`, `NetworkManager`, `gdm`).
  - Alpine: OpenRC service names (e.g. `sshd`, `networking`).

## `build` (optional)
Object controlling output format and SBOM generation:

- `output` (string): Output format. One of:
  - `iso` (default) — bootable live CD/DVD. No persistence by default; the live init creates a tmpfs overlay so changes are lost at reboot unless a partition labeled `DISTRORUN_PERS` is attached.
  - `disk` — qcow2 disk image. Full installed system, persistent. Drop-in for virt-manager / QEMU / VMware (convert to vmdk first for VMware).
  - `img` — raw USB image with two partitions: a boot partition with squashfs + GRUB, and a `DISTRORUN_PERS`-labeled ext4 partition that the live init mounts as the overlay upper layer (persistent).
- `disk_size` (string): Disk size for `output: disk`. Format `<int>G` or `<int>M`. Default `4G`.
- `persist_size` (string): Persistence partition size for `output: img`. Format `<int>G` or `<int>M`. Default `2G`.
- `sbom` (boolean): Generate an SPDX 2.3 JSON Software Bill of Materials. Uses Trivy when available, otherwise an apk-based scanner for Alpine. Default `false`.

## Key Rules
1. For Fedora, `distro.type` is optional but recommended; defaults to `server` if omitted.
2. For Alpine, `distro.type` must NOT be included.
3. At least one user is required.
4. Each user must have both `name` and `password`.
5. No additional properties are allowed at any level — only the keys documented above are valid.
6. `build.output: disk` is the right choice for "I want a VM image I can drop into virt-manager/VMware and boot directly". `iso` is for live testing. `img` is for USB sticks where you want persistence on the stick itself.

## Quick Decision Guide

| Goal | Use |
|---|---|
| Try a config in QEMU temporarily | `output: iso` (or omit `build`) |
| Daily-driver VM for virt-manager / VMware | `output: disk` with `disk_size: 20G` |
| Persistent live USB | `output: img` with `persist_size: 4G` |
| Headless server image | `distro.base: fedora`, `distro.type: server` |
| Desktop with GNOME | `distro.base: fedora`, `distro.type: workstation` |
| Smallest possible image | `distro.base: alpine` |
