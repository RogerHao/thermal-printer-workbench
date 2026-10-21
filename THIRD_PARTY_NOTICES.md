# Third-party notices and provenance

Project-owned code and documentation are licensed under **GPL-3.0-or-later**.
The complete license is in [LICENSE](LICENSE). Original notices below retain
their own terms. No vendor affiliation or endorsement is implied.

## LZO

`src/macos/LzoCompress.c` links the separately installed `liblzo2` library.
LZO is copyright Markus F. X. J. Oberhumer and distributed under GPL-2.0-or-later;
the project selects GPL version 3 or later for its own code. LZO's permission
to use a later GPL version accommodates this choice. It is **not** an MIT library.

- [Upstream and license options](https://www.oberhumer.com/opensource/lzo/)
- [LZO license text](LICENSES/LZO-GPL-2.0-or-later.txt)

This source release contains the helper source, not an LZO binary or source copy.
Homebrew supplies LZO independently. Anyone distributing a combined binary must
also satisfy the applicable GPL source and notice requirements for that distribution.

## Protocol research references

The encoders were implemented from protocol observations and analysis of vendor
applications. The following projects informed the investigation. Their license
notices are retained conservatively for protocol/reference provenance; they are
not installed as runtime packages or vendored in this repository.

| Project                                                              | Reference scope                         | Upstream terms / notice                                                                                                    |
| -------------------------------------------------------------------- | --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| [paperang-p2-lib](https://github.com/mdj2812/paperang-p2-lib)        | P2 framing and transport comparison     | [MIT](LICENSES/paperang-p2-lib-MIT.txt)                                                                                    |
| [paperang-cli](https://github.com/wyrtensi/paperang-cli)             | P2 BLE/Classic comparison               | [MIT](LICENSES/paperang-cli-MIT.txt)                                                                                       |
| [python-paperang](https://github.com/tinyprinter/python-paperang)    | Historical framing comparison           | [MIT](LICENSES/python-paperang-MIT.txt)                                                                                    |
| [poooli](https://github.com/MiniXC/poooli)                           | Older 384-dot model, LZO/XOR comparison | Metadata declares MIT; no standalone license at the recorded revision. Reference only; its implementation is not included. |
| [REA](https://github.com/morluto/rea)                                | APK analysis workflow                   | MIT; research tool only                                                                                                    |
| [jadx-headless-mcp](https://github.com/1013503897/jadx-headless-mcp) | Decompiled-method inspection            | Apache-2.0; research tool only                                                                                             |
| [GhidraMCP](https://github.com/LaurieWired/GhidraMCP)                | Native analysis reference               | Apache-2.0; research tool only                                                                                             |

Exact research revisions are in [references/manifest.json](references/manifest.json).
Vendor APKs, extracted code, vendor native libraries and firmware are not distributed.
Protocol documentation describes interoperability behavior; it is not vendor source code.

## Runtime dependencies and fonts

Python dependencies are resolved by `uv.lock`: FastAPI (MIT), Pillow (MIT-CMU),
python-multipart (Apache-2.0) and Uvicorn (BSD-3-Clause), plus their transitive
dependencies. Installed distributions retain their own license metadata and notices.
Review the lockfile and installed notices before redistributing dependencies.

macOS IOBluetooth/CoreBluetooth frameworks and system fonts are supplied by the
operating system. No Apple frameworks or fonts are copied into the repository.
Custom fonts must be installed separately under terms appropriate for their use.
