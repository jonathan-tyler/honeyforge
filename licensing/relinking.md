# Rebuilding the OpenTUI native library

The runtime carries unmodified source archives for OpenTUI, FFmpeg, and zlib,
not just URLs, because the native distribution statically links FFmpeg.
`sources.json` specifies archive identities and SHA-256 checksums; publishing
fails if any archive is unavailable or differs.

Extract the OpenTUI archive and follow its native build documentation and pinned
tool versions. `packages/native/scripts/build-ffmpeg.ts` owns the exact FFmpeg
configuration. Its source is included; refer also to the installed native package's
`FFMPEG-SOURCE.md`. Extract the FFmpeg and zlib archives when preparing a modified
library and adapt the source input to the desired changes. Rebuild FFmpeg and then
OpenTUI's `libopentui.so` for Linux x86_64 glibc. These native rebuilds require the
upstream build toolchain; the minimal honeyforge runtime intentionally does not
contain it. Bun used by upstream native-build scripts is not the application runtime.

Replace the installed `node_modules/@opentui/core-linux-x64/libopentui.so`, or set
`OPENTUI_LIB_PATH` to a compatible rebuilt shared library when launching the
application. No signature or checksum gate prevents loading a modified native
library. Preserve the native ABI expected by the matching JavaScript package.

The application is compiled JavaScript plus MIT source; no proprietary linkable
application objects are required. Original native package notices and complete
OpenTUI sources remain available alongside the covered library. Do not remove
these source and notice artifacts from a redistributed image without arranging
an independently compliant LGPL distribution mechanism.
