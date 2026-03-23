# DistroRun YAML Schema Reference

DistroRun uses a declarative YAML file to define a custom Linux OS image.

## Required Fields
- `version` (string): Config file version, e.g. "1", "1.0", "1.0.12".
- `name` (string): Human-readable build name, e.g. "my-fedora-server".
- `distro` (object): Target OS definition. Must contain `base`.
- `users` (array): At least one user must be defined.

## `distro` Object
- `base` (string, required): Target distribution. Allowed values: `fedora`, `alpine`.
- `type` (string): System profile. **Required for Fedora** (`server` or `workstation`). **Must be omitted for Alpine**.

## `packages` (optional)
Array of strings. Packages to install via the distro's package manager (dnf for Fedora, apk for Alpine).
Do NOT include base system packages (systemd, linux-kernel) — the engine handles those.

## `users` (required)
Array of objects. Each user must have:
- `name` (string): UNIX username (e.g. root, admin).
- `password` (string): Plain-text password (hashed at build time via SHA-512).

## `services` (optional)
Object with one key:
- `enable` (array of strings): Services to start at boot (e.g. nginx, sshd, gdm).

## `build` (optional)
Object with one key:
- `sbom` (boolean): If true, generates an SPDX JSON Software Bill of Materials. Default: false.

## Key Rules
1. For Fedora, `distro.type` is REQUIRED (either "server" or "workstation").
2. For Alpine, `distro.type` must NOT be included.
3. At least one user is required.
4. Each user must have both `name` and `password`.
5. No additional properties are allowed — only the keys documented above are valid.
