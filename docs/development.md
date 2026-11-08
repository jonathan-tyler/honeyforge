# Development

Use a Linux amd64 host with rootless Podman and the Dev Container CLI available.
No host Node installation is needed for application tasks. The CLI's own runtime
is a host prerequisite, not the application runtime. Do not nest a container engine
inside development or mount its socket.

From the repository root:

```sh
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD"
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" npm run verify
```

The development target restores pinned tools in `/opt/honeyforge-tools`, placing
`tsc`, `tsserver`, and `typescript-language-server` on PATH. The lifecycle hook
runs `npm ci` in the mounted repository. `nonroot` has a real writable home;
the CLI aligns its identity with the host user. Only this repository is mounted.
After changing the lockfile or container definition, rebuild/recreate development
with the CLI rather than repairing an existing container manually.

## Quality tasks

Run these **inside development**, using CLI `exec` as above:

- `npm ci`: clean, locked dependency restoration, including native optional packages.
- `npm run build`: composite ESM compilation and production architecture checks.
- `npm run typecheck`: forced TypeScript project build.
- `npm run lint`: typed ESLint, resolved ownership rules, and strict Pyright for
  the host-only PTY harness. Python itself is not installed in development.
- `npm run format:check` / `npm run format`: Prettier validation / formatting.
- `npm test`: valid/invalid import, semantic public-surface, and package-graph fixtures.
- `npm run check:architecture`: production lint plus manifest/project graph validation.
- `npm run test:lsp`: real stdio initialize, TS2322 mismatch, correction/clear, shutdown.
- `npm run verify`: all of the above checks in fail-fast order.
- `npm start`: compiled smoke application with Node's required experimental FFI switch.
  Enter an interactive container terminal first; use q to quit.

The LSP check uses a disposable configured TypeScript document, not a version-only
probe. Its client declares diagnostic support, and it removes its temporary files.

## Runtime verification and dependency maintenance

Follow [runtime.md](runtime.md) to build and exercise the independent runtime image.
Generated artifacts belong in `output/` or `tests/output/`; neither is source.
Native distribution directories and licenses must survive production restoration.

After updating dependencies, regenerate `licensing/dependencies.json` with
`node licensing/inventory.mjs`, review all license/provenance changes, and run
`npm audit` and `npm audit --omit=dev`. Audit results are observations, not a
substitute for applicability triage. Do not blindly apply breaking audit fixes.
Refresh Hummingbird's catalog, platform manifests, SBOM, and vulnerability data
when updating base digests; preserve source-tag/platform comments in Containerfile.
