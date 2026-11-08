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
- `npm test`: component observations, preview composition, valid/invalid import,
  semantic public-surface, and package-graph fixtures.
- `npm run test:components`: component-owned tests through the public observation surface.
- `npm run check:architecture`: production lint plus manifest/project graph validation.
- `npm run test:lsp`: real stdio initialize, TS2322 mismatch, correction/clear, shutdown.
- `npm run verify`: all of the above checks in fail-fast order.
- `npm start`: compiled fake-backed attention inbox with Node's experimental FFI switch.
  Enter an interactive container terminal first; use q to quit. No MCP or database.

## Reading preview

After `npm run build`, run inside an interactive development terminal:

```sh
npm start
npm start -- --scenario empty
npm start -- --scenario live
```

The default is `initial`; `--scenario initial` is equivalent. Every launch visibly
identifies fake data and resets state. Initial has five items spanning all five kinds,
unequal descriptions, CJK and composed/combining Unicode, optional fields, and two
distinct group identities sharing a label. Empty has no items. Live starts with the
same five, then adds one notice three seconds after observation starts; it never
changes the surviving selected identity. Invalid arguments fail before terminal setup.

Use j/k or arrows to select, g/G for first/last, Enter to read, and Esc to return
to the list. While reading, j/k scroll, Ctrl-d/u or PageDown/PageUp page, and g/G
jump to the start/end. Details follow selection beside the list at 100 columns or
wider; below that width Enter opens full-screen details. q quits in either mode.
All identity, description, source, and opaque context text is available in details;
row ellipses do not discard it. Resize is supported. Below 24 columns or 7 rows,
an enlarge-terminal message replaces the view; q still quits.

Rows use `?`, `◇`, `≡`, `!`, and `·` for question, approval, review, action, and
notice. Framing is padded by display cells, not JavaScript string length. No mouse
interaction, path opening, or item mutation is provided. See [runtime.md](runtime.md)
for independent-image launches and the automated terminal oracle.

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
