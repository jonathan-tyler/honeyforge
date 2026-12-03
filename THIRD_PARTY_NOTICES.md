# Third-party notices

The MIT grant for honeyforge covers its original code, not its dependencies or base image.
No third-party source snippets are copied into the application.

The independently packaged Attention Inbox preserves its original source
attribution in [attention-inbox/NOTICE.md](attention-inbox/NOTICE.md). Its
dependencies and runtime bases retain their respective upstream licenses.

## npm inventory and attribution

[`licensing/dependencies.json`](licensing/dependencies.json) inventories every locked
third-party direct/transitive distribution, including development and platform-optional packages:
exact version, registry origin, integrity, affected path, license, attribution location,
inclusion, and modifications. Regenerate inside development with
`node licensing/inventory.mjs` from `ui/` after changing `ui/package-lock.json`;
review new permissions. Paths within the inventory are UI-project-relative.

The runtime retains runtime dependency libraries, original copyright/license files,
and assets. Development packages, OpenTUI's test declarations/test-only entrypoint,
and the compiler-only TypeScript peer of `bun-ffi-structs` are omitted from packaging.
Retained library and asset bytes are unchanged; the inventory records these omissions.

The terminal directly uses `string-width` (MIT, Copyright Sindre Sorhus), from
<https://github.com/sindresorhus/string-width>, for display-cell measurement.
Its original `node_modules/string-width/license` is retained with the package;
the lockfile/inventory pins its registry origin and integrity. Its transitive
dependencies were already included through OpenTUI and remain unmodified.
Synthetic preview text is original honeyforge data, not a third-party asset.
First-party workspace packages and npm links are not third-party distributions
and are excluded from that inventory; the root MIT grant covers them.

### Bundled parser/query assets and layout code

Core's `assets/` directory retains JavaScript WASM from tree-sitter-javascript
v0.25.0 (MIT, Copyright 2014 Max Brunsfeld); TypeScript/TSX from
tree-sitter-typescript v0.23.2 (MIT, Copyright 2017 Max Brunsfeld); Markdown/inline
from tree-sitter-markdown v0.5.1 (MIT, Copyright 2021 Matthias Deiml); and Zig from
tree-sitter-zig v1.1.2 (MIT, Copyright 2024 Amaan Qureshi). Their exact original
license texts are checksum-verified and retained under `/app/licensing/sources/`.
The corresponding tagged repository origins are encoded in `licensing/sources.json`.

SCM highlight/injection queries also include nvim-treesitter material under
Apache-2.0. Its full license is retained in the same directory. Upstream combines
queries and modifies Markdown highlights; these bundled modifications are retained
unchanged by honeyforge. JSX query provenance includes commit
`a8c082b4f5b3b70bde2ffb08cc112dfd7e515fb3`. Other upstream query URLs were moving
branches: their exact historical commits are not asserted. The exact bundled bytes
and upstream parser configuration remain in the hash-pinned OpenTUI source archive.
The selected nvim-treesitter revision has no root NOTICE file (upstream returned 404).

The native layout engine includes Yoga (MIT, Copyright Facebook, Inc. and its
affiliates). `licensing/yoga-LICENSE` retains its grant from the source archive's
`packages/native/src/vendor/zig-deps.tar.gz` → `yoga/LICENSE`. That vendored archive
also contains the corresponding Ghostty/uucode/Yoga sources used by OpenTUI;
its exact identity is covered by the enclosing OpenTUI archive hash. These native
dependencies are inventoried by their enclosing OpenTUI distribution, not an
unverified independent version. No copied source or assets are blanket-relicensed.

## OpenTUI native library and assets

`node_modules/@opentui/core` is MIT-licensed OpenTUI, from
<https://github.com/anomalyco/opentui>. Its matching glibc x64 native
distribution is `node_modules/@opentui/core-linux-x64`, including `libopentui.so`.
The native package declares **MIT AND LGPL-2.1-or-later**, not MIT alone.

Retain the native distribution's `LICENSE`, `LICENSE-GHOSTTY`, `LICENSE-FFMPEG`,
`FFMPEG-SOURCE.md`, `LICENSE-ZLIB`, `LICENSE-LCMS2`, `LICENSE-LIBWEBP`,
`PATENTS-LIBWEBP`, `AUTHORS-LIBWEBP`, `LICENSE-STB`, and `LICENSE-WUFFS`.
These preserve OpenTUI, Ghostty/uucode, Unicode V3, UTF-8 decoder, FFmpeg, zlib,
Little CMS, libwebp, stb, and Wuffs notices and grants. Use stb's MIT option;
its original dual-license text remains intact. Preserve all assets shipped in
the core distribution; do not assume unused native features remove their obligations.

FFmpeg 9.0.2 is statically linked, unmodified, under LGPL-2.1-or-later. GPL and
nonfree features are disabled upstream. The runtime includes corresponding
OpenTUI, FFmpeg, and zlib source archives with verified hashes in
`/app/licensing/sources/`; exact origins/hashes are in
[`licensing/sources.json`](licensing/sources.json). See
[`licensing/relinking.md`](licensing/relinking.md) for rebuilding and substituting
the native library. Modification and reverse engineering for debugging such
modifications are permitted; no honeyforge restriction overrides these rights.

## Base image

The independent Hummingbird Node runtime base retains its original layers, RPM
metadata, and available notices in place; nothing is stripped by honeyforge. The
app-owned `ui/apps/honeyforge-tui/Containerfile` pins its exact linux/amd64 identity. Publisher source, package
licenses, SBOM, and vulnerability data are available from
<https://api-hummingbird.hummingbird-project.io/v1/images/nodejs> and
<https://gitlab.com/redhat/hummingbird/containers>. Base software is not
relicensed by honeyforge. Inspect the selected base's SBOM and notices when
refreshing either image digest.

[`licensing/base-runtime.json`](licensing/base-runtime.json) records the publisher's
linux/amd64 runtime-package inventory, versions, licenses, purls, and source-RPM
identities for that base digest. Regenerate with
`node licensing/base-inventory.mjs <exact-default-tag>` from `ui/` after refreshing the base.
The default base omits the top-level npm license. The runtime copies the original
notice from the matching builder RPM to `/usr/share/licenses/npm12/LICENSE`.
The inventory and publisher source links do not assert that every inherited package
has a standalone copyright file, or waive any upstream redistribution obligation.

The runtime additionally carries matching ICU 78.3 data from the pinned builder's
`nodejs26-full-i18n` package. Its original Unicode-3.0 grant and bundled third-party
notices remain at `/usr/share/licenses/nodejs26-full-i18n/LICENSE`. The data is
unmodified. [`licensing/runtime-additions.json`](licensing/runtime-additions.json)
records the producing image, RPM/source-RPM identities, installed paths, and hashes
of the ICU data and npm notice, separately from the default-base inventory.
