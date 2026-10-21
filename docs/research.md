# Research method and reproducibility

REA and JADX were used to inspect application call paths and distinguish model
branches before implementing a small independent host-side driver. REA 6.7.0
and its pinned JADX 0.7.1 integration were used for the original analysis.
AI research assisted discovery; authoritative evidence came from pinned artifacts,
method-level inspection, transport replies and physical paper observations.
Neither REA nor an AI account is a runtime dependency of the workbench.

## Recorded artifacts

| Application         | Package              | Version / code  | SHA-256                                                            |
| ------------------- | -------------------- | --------------- | ------------------------------------------------------------------ |
| Paperang            | `cn.paperang.mm`     | 7.60.90 / 76090 | `2d53672d1bec92294ae09a68e30a94f4f1bccfda6acd4419381b4b99a342c070` |
| Legacy Poooli/Hanin | `com.poooli.printer` | 3.9.4 / 3090400 | `636e16b1ebb33c27ac7e4dafcf30191a3f72224d6acf3fde0712faddd93a166d` |

Sources: [Paperang store listing](https://a.app.qq.com/o/simple.jsp?pkgname=cn.paperang.mm)
and [legacy Poooli listing](https://a.app.qq.com/o/simple.jsp?pkgname=com.poooli.printer).
The retained Poooli package is not the vendor's current recommended successor.
Both original APKs passed Android signature verification; the signing certificate
was not independently pinned to a vendor-controlled reference. Store availability
and version may change. The packages are not redistributed here.

## Reproduction workflow

1. Acquire an application from the vendor or its linked store. Record package,
   version, SHA-256, source and signature result in ignored local research storage.
2. Install the desired REA/JADX tools separately, following their upstream
   instructions. Compare their versions with the recorded research revisions.
3. Trace model selection, actual print entry points, image packing, Bluetooth
   transport, frame encoding and reply parsing. Method names/constants alone are
   weaker evidence than a complete call path.
4. Reimplement interoperability behavior, retain attribution, and avoid importing
   vendor implementation files or native libraries into this source repository.
5. Validate encoders on synthetic rasters; compare decompressed data and checksums.
6. Scan the real device, verify its branch, perform a bounded status/feed test and
   only then a small print. Record physical confirmation separately from TX/RX.
7. Change one quality parameter at a time and keep paper, charge and pacing
   conditions consistent. Density and power changes can confound comparisons.

The app's full image-processing implementation was not reconstructed. The
workbench uses Pillow dithering/thresholding and its own explicit line enhancement.
Host-side transport logs are not an over-the-air HCI capture. There is no claim
of byte-identical compressed output to the vendor library; LZO round-trip raster
identity and actual printer acceptance are the relevant implemented checks.

Exact public repository revisions are in [the reference manifest](../references/manifest.json).
Personal research chats, original logs/media, local tool installations and raw
vendor extraction output are intentionally not part of the source release.
